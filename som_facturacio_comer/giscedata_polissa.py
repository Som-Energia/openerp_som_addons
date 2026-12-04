# -*- coding: utf-8 -*-
from __future__ import absolute_import
from datetime import datetime, timedelta

from osv import osv, fields
from tools.translate import _
from giscedata_facturacio.giscedata_polissa import INTERVAL_INVOICING_FIELDS
from giscedata_polissa.giscedata_polissa import CONTRACT_STATES_ACTIVE


class GiscedataPolissa(osv.osv):
    """Pòlissa per afegir el camp teoric_maximum_consume_gc."""

    _name = "giscedata.polissa"
    _inherit = "giscedata.polissa"

    def _ff_observations_first_line(self, cursor, uid, ids, args, fields, context=None):
        if context is None:
            context = {}
        res = dict.fromkeys(ids, False)
        for pol_id in ids:
            observacions = self.read(
                cursor, uid, pol_id, ["observacions_comptables"], context=context
            )["observacions_comptables"]
            if observacions:
                res[pol_id] = observacions.splitlines()[0]

        return res

    def _ff_data_ultima_factura(self, cursor, uid, ids, args, fields, context=None):
        if context is None:
            context = {}
        fact_obj = self.pool.get("giscedata.facturacio.factura")
        res = dict.fromkeys(ids, False)
        for pol_id in ids:
            fact_date = (
                fact_obj.q(cursor, uid)
                .read(["date_invoice"], order_by=["invoice_id.date_invoice.desc"], limit=1)
                .where([("polissa_id", "=", pol_id)])
            )
            if len(fact_date):
                res[pol_id] = fact_date[0].get("date_invoice")

        return res

    def get_modcontractual_intervals(
            self, cursor, uid, polissa_id, data_inici, data_final, with_power=True, context=None):
        if context is None:
            context = {}

        modcon_o = self.pool.get('giscedata.polissa.modcontractual')
        price_o = self.pool.get('product.pricelist')
        ctx = context.copy()
        ctx.update({
            'ffields': INTERVAL_INVOICING_FIELDS + ['llista_preu']
        })

        dates_de_tall = super(GiscedataPolissa, self).get_modcontractual_intervals(
            cursor, uid, polissa_id, data_inici, data_final, with_power=with_power, context=ctx)

        llista_preu_dades = []
        indexed_formula_old = None

        for mod_data in sorted(dates_de_tall.keys()):
            values = ['llista_preu', 'data_inici', 'data_final']
            modcon_dades = modcon_o.read(
                cursor, uid, dates_de_tall[mod_data]['id'],
                values, context=context
            )

            llista_preu_dades.append((
                dates_de_tall[mod_data]['id'],
                mod_data,
                modcon_dades['llista_preu'][0],
            ))
        llista_preus = [dada[2] for dada in llista_preu_dades]
        if len(set(llista_preus)) > 1:

            for modcon_id, mod_data, llista_preu_id in llista_preu_dades:
                indexed_formula = price_o.read(cursor, uid, llista_preu_id, ['indexed_formula'],
                                               context=context)['indexed_formula']

                if indexed_formula != indexed_formula_old and indexed_formula_old is not None:
                    # updatar registre
                    dates_de_tall[mod_data]['changes'] = ['potencia']

                indexed_formula_old = indexed_formula

        return dates_de_tall

    def _ff_data_prevista_comunicacio_renovacio(
        self, cursor, uid, ids, name, args, context=None
    ):
        res = dict.fromkeys(ids, False)  # type: dict[int, str | bool]
        config = self.pool.get("res.config")
        try:
            dies_avis = int(config.get(cursor, uid, "flag_renovar_contractes", "0"))
            no_comunicar_mateixa_tarifa = int(
                config.get(cursor, uid, "no_comunicar_mateixa_tarifa", "0")
            )
        except (TypeError, ValueError):
            return res
        if not dies_avis or not ids:
            return res

        # Billing modes are global configuration, even for users without billing access.
        mode_obj = self.pool.get("giscedata.polissa.mode.facturacio")
        mode_ids = mode_obj.search(cursor, 1, [("comunicar_via_email", "=", True)])
        modes_email = set(mode["code"] for mode in mode_obj.read(cursor, 1, mode_ids, ["code"]))
        if not modes_email:
            return res

        for polissa in self.simple_browse(cursor, uid, ids, context=context):
            # Same eligibility as calc_polisses, but without the date cutoff.
            if not self._pot_comunicar_renovacio(polissa, modes_email, no_comunicar_mateixa_tarifa):
                continue
            data_renovacio = datetime.strptime(polissa.data_renovacio, "%Y-%m-%d")
            res[polissa.id] = (data_renovacio - timedelta(days=dies_avis)).strftime("%Y-%m-%d")

        return res

    def _pot_comunicar_renovacio(self, polissa, modes_email, no_comunicar_mateixa_tarifa):
        if (
            not polissa.data_renovacio or polissa.data_comunicada
            or not polissa.active or not polissa.renovacio_auto
            or polissa.state not in CONTRACT_STATES_ACTIVE
            or polissa.enviament not in ("email", "postal+email")
            or polissa.mode_facturacio not in modes_email
        ):
            return False
        llista_renovacio = self.get_llista_preu_renovacio(polissa)
        return (
            bool(llista_renovacio) and llista_renovacio.comunicar_via_email
            and (not polissa.next_pricelist_id or llista_renovacio.active)
            and (not no_comunicar_mateixa_tarifa or llista_renovacio != polissa.llista_preu)
        )

    _columns = {
        "teoric_maximum_consume_gc": fields.float(
            digits=(8, 2),
            string="Teoric maximum consume Grans Contractes",
            help=u"Màxim consum mensual teòric d'un contracte amb categoria Gran Consum associat a la validació SF03.",  # noqa: E501
        ),
        "observacions_comptables": fields.text("Accounting Observations"),
        "resum_observacions_comptables": fields.function(
            _ff_observations_first_line,
            type="text",
            method=True,
            string=_("Accounting observations"),
        ),
        "data_ultima_factura": fields.function(
            _ff_data_ultima_factura, type="date", method=True, string=_("Last invoice date")
        ),
        "data_prevista_comunicacio_renovacio": fields.function(
            _ff_data_prevista_comunicacio_renovacio,
            type="date",
            method=True,
            store=False,
            readonly=True,
            string=u"Data prevista de comunicació",
            help=u"A partir d'aquesta data, la tasca programada pot posar el correu a la cua.",
        ),
    }


GiscedataPolissa()


class GiscedataPolissaModcontractual(osv.osv):
    """Modificació Contractual d'una Pòlissa."""

    _name = "giscedata.polissa.modcontractual"
    _inherit = "giscedata.polissa.modcontractual"

    _columns = {
        "teoric_maximum_consume_gc": fields.float(
            digits=(8, 2), string="Teoric maximum consume Grans Contractes"
        )
    }


GiscedataPolissaModcontractual()
