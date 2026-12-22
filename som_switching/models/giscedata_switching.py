# -*- coding: utf-8 -*-
from __future__ import absolute_import

from osv import osv, fields
from datetime import datetime, date
from tools.translate import _
import pooler

from giscedata_switching_comer.giscedata_switching import POTENCIES_TRIFASIQUES


class GiscedataSwitchingAparell(osv.osv):

    _name = "giscedata.switching.aparell"
    _inherit = "giscedata.switching.aparell"

    def calcula_lloguer_comptador(
        self, cursor, uid, ids, tarifaatr=None, potencia=None, context=None
    ):
        """En funció del tipus d'aparell, calcula el lloguer del comptador"""
        if isinstance(ids, (tuple, list)):
            ids = ids[0]

        irdata_obj = self.pool.get("ir.model.data")
        uom_obj = self.pool.get("product.uom")
        pm_obj = self.pool.get("giscedata.switching.pm")
        product_obj = self.pool.get("product.product")
        pricelist_obj = self.pool.get("product.pricelist")
        tarifa_obj = self.pool.get("giscedata.polissa.tarifa")

        # Tarifes electricitat
        tar_elec_data = irdata_obj._get_id(
            cursor, uid, "giscedata_facturacio", "pricelist_tarifas_electricidad"
        )

        tar_elec_id = irdata_obj.read(cursor, uid, tar_elec_data, ["res_id"])["res_id"]

        # TODO: es podria tenir en compte any de traspas
        # Unitats de mesura ALQ/mes i ALQ/dia
        data_names = ["uom_aql_elec_dia", "uom_aql_elec_mes"]
        uom_alq_datas = irdata_obj.search(
            cursor, uid, [("model", "=", "product.uom"), ("name", "in", data_names)]
        )

        uom_alq_ids = [p["res_id"] for p in irdata_obj.read(cursor, uid, uom_alq_datas, ["res_id"])]

        uom_alq_vals = uom_obj.read(cursor, uid, uom_alq_ids, ["name"])

        uoms = dict([(u["name"], u["id"]) for u in uom_alq_vals])

        # Productes de lloguer
        data_names = [
            "alq_cont_st_ea_mono_resto",
            "alq_cont_st_ea_tri",
            "alq_cont_dh_mono",
            "alq_cont_dh_tri_doble",
            "alq_conta_tele",
            "alq_conta_tele_tri",
            # 30 and AT fixed price (ALQ30)
            "alq_cont_30_default",
        ]

        alq_datas = irdata_obj.search(
            cursor, uid, [("model", "=", "product.product"), ("name", "in", data_names)]
        )

        alq_ids = [p["res_id"] for p in irdata_obj.read(cursor, uid, alq_datas, ["res_id"])]

        alq_vals = product_obj.read(cursor, uid, alq_ids, ["list_price", "code", "uom_id"])

        preus = dict(
            [
                (a["code"], {"preu": a["list_price"], "uom": uoms["ALQ/mes"], "id": a["id"]})
                for a in alq_vals
            ]
        )

        # Dades de l'aparell
        aparell_vals = self.read(cursor, uid, ids, ["tipus_em", "propietat", "pm_id"])

        pm_vals = pm_obj.read(cursor, uid, aparell_vals["pm_id"][0], ["mode_lectura", "tensio_pm"])

        # DH segons Tarifa
        es_dh = False
        es_30 = False
        if tarifaatr:
            # 3.0 fare, fixed price
            if tarifaatr == "003":
                es_30 = True

            tar_id = tarifa_obj.get_tarifa_from_ocsum(cursor, uid, tarifaatr)

            if tar_id:
                es_dh = tarifa_obj.get_num_periodes(cursor, uid, [tar_id]) > 1
            tar_vals = tarifa_obj.read(cursor, uid, tar_id, ["tipus"])
            if tar_vals["tipus"] == "AT":
                es_30 = True

        # Telegestió?
        es_tg = pm_vals["mode_lectura"] == "4"

        # Trifàsic segons potència
        es_trifasic = potencia and potencia in POTENCIES_TRIFASIQUES or False
        es_trifasic = es_trifasic or pm_vals["tensio_pm"] == 400

        # Escullim el producte de lloguer
        if es_30:
            alq = "ALQ30"
        elif es_tg:
            # Telegestió
            alq = es_trifasic and "ALQ20" or "ALQ19"
        elif es_dh:
            # DH
            alq = es_trifasic and "ALQ07" or "ALQ06"
        else:
            # Resta
            alq = es_trifasic and "ALQ03" or "ALQ02"

        # Calculem el preu per dia
        ctx = {"date": datetime.today().strftime("%Y-%m-%d")}
        preu_mes = pricelist_obj.price_get(
            cursor, uid, [tar_elec_id], preus[alq]["id"], 1.0, context=ctx
        )[tar_elec_id]

        preu = uom_obj._compute_price(cursor, uid, uoms["ALQ/mes"], preu_mes, uoms["ALQ/dia"])

        txt = (
            (
                " ".join(
                    [
                        pm_vals["mode_lectura"],
                        str(tarifaatr),
                        str(potencia),
                        str(pm_vals["tensio_pm"]),
                    ]
                )
            )
            + "->"
            + alq
        )

        vals = {
            "preu_lloguer": round(preu, 6),  # pylint: disable=round-builtin
            "lloguer": True,
            "uom_id": uoms["ALQ/dia"],
            "txt": txt,
        }

        return vals


GiscedataSwitchingAparell()


class GiscedataSwitching(osv.osv):
    """Classe per gestionar el canvi de comercialitzador"""

    _name = "giscedata.switching"
    _inherit = "giscedata.switching"

    def activa_cas_atr(self, cursor, uid, sw, context=None):
        if context is None:
            context = {}
        if sw.proces_id.name == "M1" and sw.step_id.name == "03":
            # The standard flow can notify incidents without a contractual
            # activation, respecting the import/activation notification flags.
            return super(GiscedataSwitching, self).activa_cas_atr(
                cursor, uid, sw, context=context
            )
        act_obj = self.pool.get("giscedata.switching.activation.config")
        helperdist_obj = self.pool.get("giscedata.switching.helpers.distri")
        helpercomer_obj = self.pool.get("giscedata.switching.helpers")
        if sw.whereiam == "distri":
            helper_obj = helperdist_obj
            whereiam = _(u"Distribuidora")
        else:
            helper_obj = helpercomer_obj
            whereiam = _(u"Comercializadora")

        method_names = act_obj.get_activation_method(cursor, uid, sw.get_pas(), context=context)
        if not method_names:
            return [
                _(u"Atenció"),
                _(
                    u"Activació cas %s-%s no implementada/activada a %s.\n\n"
                    u"Pots consultar les activacions disponibles a:\n"
                    u"* Gestió ATR -> Configuració -> Activacions de Casos ATR"
                )
                % (sw.proces_id.name, sw.step_id.name, whereiam),
            ]
        else:
            all_res = []
            all_res_description = []
            for method_name in method_names:
                method_caller = getattr(helper_obj, method_name, False)
                if not method_caller and helper_obj != helpercomer_obj:
                    # Els metodes comuns estan al de comer, busquem allà
                    method_caller = getattr(helpercomer_obj, method_name, False)
                if not method_caller:
                    raise osv.except_osv(
                        _("Error"),
                        _(
                            "No s'ha pogut activar el cas {0} perqué no es troba el "
                            "métode d'activació {1}."
                        ).format(sw.name, method_name),
                    )
                init_str = _(u"Resultat Activacio:\n")
                db = pooler.get_db(cursor.dbname)
                tmp_cursor = db.cursor()
                msg_h = ""
                try:
                    res = method_caller(tmp_cursor, uid, sw.id, context=context)
                    if len(res) == 2:
                        msg = res[0] + ": " + res[1]
                        all_res.append(res[0].upper())
                        all_res_description.append(res[1])
                    elif len(res) == 1:
                        msg = res[0]
                        all_res.append("INFO.")
                        all_res_description.append(res[0])
                    elif not res:
                        continue
                    else:
                        raise Exception(
                            "ERROR", _(u"La activacio no ha retornat la informacio esperada")
                        )
                    msg_h = init_str + msg
                    tmp_cursor.commit()
                except Exception as e:
                    msg_h = init_str + str(e)
                    tmp_cursor.rollback()
                    return ("ERROR", str(e))
                finally:
                    tmp_cursor.close()
                    db = pooler.get_db(cursor.dbname)
                    tmp_cursor = db.cursor()
                    self.update_deadline(tmp_cursor, uid, sw.id)
                    self.historize_msg(tmp_cursor, uid, sw.id, msg_h, context=context)
                    tmp_cursor.commit()
                    tmp_cursor.close()
            if "ERROR" in all_res:
                final_res = ["ERROR"]
            elif "OK" in all_res:
                final_res = ["OK"]
            else:
                final_res = [all_res[0]]

            n_msg = ""
            try:
                init_str = _(u"Resultat Notificacio:\n")
                notificate_on_activate = int(
                    self.pool.get("res.config").get(cursor, 1, "sw_notificate_on_activate", "0")
                )
                if notificate_on_activate and final_res[0] != "ERROR":
                    pas = sw.get_pas()
                    if pas.notificacio_pendent:
                        ctx = context.copy()
                        ctx["check_cas_tancat_on_activate"] = True
                        ares = sw.notifica_a_client(context=ctx)
                        n_msg = init_str + ares[1]
                        self.historize_msg(cursor, uid, sw.id, n_msg, context=context)
            except Exception as e:
                n_msg = init_str + str(e)
                self.historize_msg(cursor, uid, sw.id, n_msg, context=context)

            final_res.append("\n\n".join(all_res_description + [n_msg]))
            return final_res

    def _get_last_history_line(self, cr, uid, ids, name, arg, context=None):
        """Nom de la situació de la instal·lació"""
        res = dict([(i, "") for i in ids])

        for sw_obs in self.read(cr, uid, ids, ["user_observations"], context=context):
            if sw_obs["user_observations"]:
                usr_obs = sw_obs["user_observations"].split("\n")

                if len(usr_obs) > 1:
                    usr_obs = [o for o in usr_obs if o]
                last_line = usr_obs[0] if usr_obs else ""

                res[sw_obs["id"]] = last_line[:100]

        return res

    def _ff_get_data_accio(self, cursor, uid, ids, field_name, args, context=None):
        """Find the value of field data_accio in step '01'.
        Only search for process which are in ['a3', 'b1', 'm1', 'c1', 'c2']
        :param cursor: Database cursor
        :param uid: User id
        :param ids: cas atr id list
        :param context: Application context
        :returns data_accio
        """
        result = dict.fromkeys(ids, None)
        for sw_obs in self.read(cursor, uid, ids, ["proces_id"], context=context):
            if sw_obs["proces_id"][1].lower() in ["a3", "b1", "m1", "c1", "c2"]:
                pas_obj = self.pool.get(
                    "giscedata.switching.{}.01".format(sw_obs["proces_id"][1].lower())
                )
                pas_id = pas_obj.search(cursor, uid, [("sw_id", "=", sw_obs["id"])])
                if pas_id:
                    result[sw_obs["id"]] = pas_obj.read(cursor, uid, pas_id[0], ["data_accio"])[
                        "data_accio"
                    ]

        return result

    def _ff_get_atr_collectiu(self, cursor, uid, ids, field_name, args, context=None):
        """Find the value of field dades_cau.collectiu  in step '01'.
        Only search for process which are in ['m1', 'd1', parlar amb marta]
        :param cursor: Database cursor
        :param uid: User id
        :param ids: cas atr id list
        :param context: Application context
        :returns data_accio
        """
        result = dict.fromkeys(ids, None)
        atr_cases = ["m1", "d1"]
        for sw_obs in self.read(cursor, uid, ids, ["proces_id"], context=context):
            if sw_obs["proces_id"][1].lower() in atr_cases:
                pas_id = False
                if sw_obs["proces_id"][1].lower() == "m1":
                    pas_obj = self.pool.get(
                        "giscedata.switching.{}.05".format(sw_obs["proces_id"][1].lower())
                    )
                    pas_id = pas_obj.search(cursor, uid, [("sw_id", "=", sw_obs["id"])])
                if not pas_id:
                    pas_obj = self.pool.get(
                        "giscedata.switching.{}.01".format(sw_obs["proces_id"][1].lower())
                    )
                    pas_id = pas_obj.search(cursor, uid, [("sw_id", "=", sw_obs["id"])])

                caus = pas_obj.browse(cursor, uid, pas_id[0]).dades_cau
                value = any([cau.collectiu for cau in caus])
                result[sw_obs["id"]] = value

        return result

    def _get_pas_id(self, cr, uid, ids, context=None):
        res = []
        for sw_obs in self.read(cr, uid, ids, ["sw_id"]):
            res.append(sw_obs["sw_id"][0])

        return res

    def escull_tarifa_comer(self, cursor, uid, ids, tarifa_atr, context=None):
        if context is None:
            context = {}
        context["tarifa_atr"] = tarifa_atr
        return super(GiscedataSwitching, self).escull_tarifa_comer(
            cursor, uid, ids, tarifa_atr, context=context
        )

    def unlink(self, cursor, uid, ids, context=None):
        return self.case_and_cacs_cancel(cursor, uid, ids, context)

    def case_and_cacs_cancel(self, cursor, uid, ids, *args):
        cac_obj = self.pool.get("giscedata.atc")
        if not isinstance(ids, (list, tuple)):
            ids = [ids]

        self.case_cancel(cursor, uid, ids, *args)

        cacs_to_cancel = []
        for switching in self.browse(cursor, uid, ids):
            ref = switching.ref or switching.ref2
            if ref and 'giscedata.atc,' in ref:
                cacs_to_cancel.append(int(ref.split(',')[1]))

        if cacs_to_cancel:
            cac_obj.case_cancel(cursor, uid, cacs_to_cancel, *args)
        return True

    def importar_xml_post_hook(self, cursor, uid, sw_id, context=None):
        res = super(GiscedataSwitching, self).importar_xml_post_hook(
            cursor, uid, sw_id, context=context)
        self._update_cac_on_step_09_import(cursor, uid, sw_id, context=context)
        return res

    def _update_cac_on_step_09_import(self, cursor, uid, sw_id, context=None):
        sw = self.browse(cursor, uid, sw_id)
        if sw.step_id.name != '09':
            return
        if sw.proces_id.name not in ['R1']:
            return

        atc_obj = self.pool.get('giscedata.atc')
        atc_ids = atc_obj.search(cursor, uid, [
            ('ref', '=', 'giscedata.switching,{}'.format(sw_id)),
        ], context=context)
        if not atc_ids:
            atc_ids = atc_obj.search(cursor, uid, [
                ('ref2', '=', 'giscedata.switching,{}'.format(sw_id)),
            ], context=context)

        if not atc_ids:
            return

        for atc_id in atc_ids:
            atc = atc_obj.browse(cursor, uid, atc_id)
            if atc.process_step in ['08', '09'] and atc.state in ['open', 'pending']:
                atc_obj.write(cursor, uid, atc_id, {
                    'state': 'open',
                }, context=context)
                tracking_obj = self.pool.get('crm.time.tracking')
                tracking_ids = tracking_obj.search(
                    cursor, uid, [('code', '=', '0')], context=context)
                tracking_id = tracking_ids[0] if tracking_ids else False
                vals_log = {
                    'state': 'open',
                    'time_tracking_id': tracking_id,
                    'agent_actual': '06',
                }
                atc_obj.write(cursor, uid, atc_id, vals_log, context=context)
                atc_obj.case_log(cursor, uid, atc_id, context=context)

    def case_cancel(self, cursor, uid, ids, *args):
        if not isinstance(ids, (list, tuple)):
            ids = [ids]

        for switching in self.browse(cursor, uid, ids):
            step = switching.step_id and switching.step_id.name
            if not switching.enviament_pendent or step not in [None, '01']:
                raise osv.except_osv(
                    _(u"Warning"),
                    _(
                        "No es poden cancel·lar casos ATR en marxa, "
                        "revisa els protocols o demana ajuda."
                    ).format(switching.id),
                )
        return super(GiscedataSwitching, self).case_cancel(cursor, uid, ids, *args)

    def notifica_pas_a_client(
        self, cursor, uid, sw_id, pas_id, step_model_name,
        template_id=False, context=None,
    ):
        if step_model_name == "giscedata.switching.m1.03":
            if not self.pool.get(step_model_name).is_notification_supported(
                cursor, uid, pas_id, context=context
            ):
                return False, _(
                    u"Les incidències d'aquest M1-03 requereixen revisió manual."
                )
            if template_id:
                body = self.pool.get("poweremail.templates").read(
                    cursor, uid, template_id, ["def_body_text"], context=context
                )["def_body_text"]
                if not body or not body.strip():
                    return False, _(
                        u"Cal carregar el contingut de la plantilla M103 "
                        u"abans de notificar."
                    )
        return super(GiscedataSwitching, self).notifica_pas_a_client(
            cursor, uid, sw_id, pas_id, step_model_name,
            template_id=template_id, context=context,
        )

    _columns = {
        "user_observations": fields.text("Observaciones del usuario"),
        "last_observation_line": fields.function(
            _get_last_history_line,
            method=True,
            type="char",
            size=100,
            string="Última línia de les observacions",
            store={
                "giscedata.switching": (
                    lambda self, cr, uid, ids, c=None: ids,
                    ["user_observations"],
                    20,
                ),
            },
        ),
        "data_accio": fields.function(
            _ff_get_data_accio,
            method=True,
            type="date",
            string="Data acció del pas 01",
            store={
                "giscedata.switching.a3.01": (_get_pas_id, ["data_accio"], 20),
                "giscedata.switching.b1.01": (_get_pas_id, ["data_accio"], 20),
                "giscedata.switching.c1.01": (_get_pas_id, ["data_accio"], 20),
                "giscedata.switching.c2.01": (_get_pas_id, ["data_accio"], 20),
                "giscedata.switching.m1.01": (_get_pas_id, ["data_accio"], 20),
            },
        ),
        "collectiu_polissa": fields.related(
            "cups_polissa_id",
            "is_autoconsum_collectiu",
            type="boolean",
            string="Col·lectiu pòlissa",
            readonly=True,
        ),
        "collectiu_atr": fields.function(
            _ff_get_atr_collectiu,
            method=True,
            type="boolean",
            string="Col·lectiu pas",
            store={
                "giscedata.switching.m1.01": (_get_pas_id, ["dades_cau"], 20),
                "giscedata.switching.m1.05": (_get_pas_id, ["dades_cau"], 20),
                "giscedata.switching.d1.01": (_get_pas_id, ["dades_cau"], 20),
            },
        ),
    }

    _defaults = {"user_observations": lambda *a: ""}


GiscedataSwitching()


class GiscedataSwitchingTelefon(osv.osv):

    _name = 'giscedata.switching.telefon'
    _inherit = 'giscedata.switching.telefon'

    def get_atr_telephone_values(self, cursor, uid, partner_addr_id,
                                 context=None):
        address_obj = self.pool.get('res.partner.address')
        header_obj = self.pool.get('giscedata.switching.step.header')
        address = address_obj.read(
            cursor, uid, partner_addr_id,
            ['phone', 'mobile', 'phone_prefix', 'mobile_prefix'],
            context=context
        )
        values = []
        for number_field, prefix_field in [
            ('phone', 'phone_prefix'), ('mobile', 'mobile_prefix')
        ]:
            number = address[number_field]
            prefix = address[prefix_field]
            if not number:
                continue
            if prefix and prefix[1]:
                prefix = prefix[1]
                values.append({
                    'numero': ''.join(char for char in number if char.isdigit()),
                    'prefix': prefix[1:] if prefix.startswith('+') else prefix,
                })
            else:
                cleaned_number = header_obj.clean_tel_number(number)
                values.append({
                    'numero': cleaned_number['tel'],
                    'prefix': cleaned_number['pre'],
                })
        return values

    def dummy_create(self, cursor, uid, partner_addr_id, context=None):
        telephone_ids = []
        for values in self.get_atr_telephone_values(
                cursor, uid, partner_addr_id, context=context):
            telephone_ids.append(self.create(cursor, uid, values, context=context))
        return telephone_ids


GiscedataSwitchingTelefon()


class GiscedataFacturacioImportacioLinia(osv.osv):
    """Agrupació d'importacions"""

    _name = "giscedata.facturacio.importacio.linia"
    _inherit = "giscedata.facturacio.importacio.linia"

    def process_line_sync(self, cursor, uid, line_id, context=None):
        res = super(GiscedataFacturacioImportacioLinia, self).process_line_sync(
            cursor, uid, line_id, context=context
        )
        self.detect_and_tag_non_reinvoicing_f1_R(cursor, uid, line_id, context=context)
        return res

    def detect_and_tag_non_reinvoicing_f1_R(self, cursor, uid, line_id, context=None):
        f1n_id = self._find_rectified_by_f1(cursor, uid, line_id, context=context)
        if f1n_id and self._is_non_rectificative_f1R(cursor, uid, line_id, f1n_id, context=context):
            self._tag_non_rectificative_f1R(cursor, uid, line_id, context=context)

    def _find_rectified_by_f1(self, cursor, uid, f1r_id, context=None):
        f1r = self.browse(cursor, uid, f1r_id, context=context)
        if f1r.type_factura != 'R' or not f1r.factura_rectificada:
            return None

        params = [
            ('invoice_number_text', '=', f1r.factura_rectificada),
            ('cups_id', '=', f1r.cups_id.id),
        ]
        f1n_ids = self.search(cursor, uid, params, context=context)
        if f1n_ids:
            return f1n_ids[0]
        return None

    def _is_non_rectificative_f1R(self, cursor, uid, f1r_id, f1n_id, context=None):  # noqa: C901
        def get_name(name):
            if name == u'Lloguer equip de mesura' or name == u'Alquiler equipo de medida':
                return 'LLOG_EQ_MES'
            return name

        def search_equal_line(r_line, n_lines, valid_n_lines_ids):
            name = get_name(r_line.name)
            type = r_line.tipus
            prod = r_line.uos_id.id if r_line.uos_id else None
            quant = r_line.quantity
            price = r_line.price_unit_multi
            for n_line in n_lines:
                if n_line.id not in valid_n_lines_ids:
                    continue
                if n_line.quantity != quant:
                    continue
                if n_line.tipus != type:
                    continue
                if get_name(n_line.name) != name:
                    continue
                if prod:
                    if n_line.uos_id:
                        if n_line.uos_id.id != prod:
                            continue
                    else:
                        continue
                if type not in ['energia', 'subtotal_xml_ene', 'potencia', 'subtotal_xml_pow']:
                    if n_line.price_unit_multi != price:
                        continue

                return n_line
            return None

        def has_no_energy_power_lines(lines):
            for line in lines:
                if line.tipus in ['energia', 'subtotal_xml_ene', 'potencia', 'subtotal_xml_pow']:
                    return False
            return True

        f1r = self.browse(cursor, uid, f1r_id, context=context)
        f1n = self.browse(cursor, uid, f1n_id, context=context)

        if len(f1r.liniafactura_id) == 0:
            # Factura de la F1 que rectifica no existeix
            return False

        if len(f1n.liniafactura_id) == 0:
            # Factura de la F1 que es rectificada no existeix
            return False

        fr = f1r.liniafactura_id[0]
        fn = f1n.liniafactura_id[0]
        if len(fr.linia_ids) != len(fn.linia_ids):
            # Diferent número de linies
            return False

        to_find = set([linia.id for linia in fn.linia_ids])
        for line_r in fr.linia_ids:
            line_n = search_equal_line(line_r, fn.linia_ids, to_find)
            if not line_n:
                # Trobada una linia diferent
                return False
            to_find.remove(line_n.id)

        if to_find:
            # Trobades linies a la factura origen sense contrapart a la factura rectificativa
            return False

        if has_no_energy_power_lines(fr.linia_ids):
            if fr.amount_total != fn.amount_total:
                # Diferent Total factura
                return False

        if fr.data_inici != fn.data_inici:
            # Diferent data inici factura
            return False

        if fr.data_final != fn.data_final:
            # Diferent data final factura
            return False

        return True

    def _tag_non_rectificative_f1R(self, cursor, uid, f1r_id, context=None):
        msg = u"Script: No refacturar aquest F1, diferència 0 amb l'F1 que rectifica"
        wmsg = u"{} {}".format(date.today().strftime("%Y/%m/%d"), msg)

        user_observations = self.read(
            cursor, uid, f1r_id,
            ['user_observations']
        )['user_observations']

        if user_observations and msg in user_observations:
            return

        if user_observations:
            new_text = u'{}\n{}'.format(wmsg, user_observations)
        else:
            new_text = wmsg
        self.write(cursor, uid, f1r_id, {'user_observations': new_text})

    def _get_last_history_line(self, cr, uid, ids, name, arg, context=None):
        """Nom de la situació de la instal·lació"""
        res = dict([(i, False) for i in ids])

        for f1 in self.read(cr, uid, ids, ["user_observations"], context=context):
            if f1["user_observations"]:
                usr_obs = f1["user_observations"].split("\n")

                if len(usr_obs) > 1:
                    usr_obs = [o for o in usr_obs if o]
                last_line = usr_obs[0] if usr_obs else False

                res[f1["id"]] = last_line[:100] if last_line else False

        return res

    _columns = {
        "user_observations": fields.text("Observacions de l'usuari"),
        "last_observation_line": fields.function(
            _get_last_history_line,
            method=True,
            type="char",
            size=100,
            string="Última línia de les observacions",
            store={
                "giscedata.facturacio.importacio.linia": (
                    lambda self, cr, uid, ids, c=None: ids,
                    ["user_observations"],
                    20,
                ),
            },
        ),
    }


GiscedataFacturacioImportacioLinia()
