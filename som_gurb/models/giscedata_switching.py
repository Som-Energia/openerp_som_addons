# -*- coding: utf-8 -*-
from __future__ import absolute_import

from osv import osv
from tools.translate import _


_GURB_CANCEL_CASES = {
    "M1": ["02", "03", "04"],
}

_GURB_CLOSE_CASES = {
    "M1": ["05"],
    "D1": ["01", "02", "05"],
}


def is_unidirectional_colective_autocons_change(cursor, uid, pool, step_obj, step_id, context=None):
    if context is None:
        context = {}

    res = False

    step_obj = pool.get(step_obj)

    step = step_obj.browse(cursor, uid, step_id)
    step01_obj = pool.get('giscedata.switching.m1.01')
    # polissa_obj = pool.get('giscedata.polissa')
    step01_id = step01_obj.search(cursor, uid, [('sw_id', '=', step.sw_id.id)])
    if len(step01_id) == 0:
        # if step.data_activacio:
        #     data_consulta = datetime.strptime(step.data_activacio, '%Y-%m-%d') - timedelta(days=1)
        #     data_consulta = data_consulta.strftime('%Y-%m-%d')
        #     ctx_on_date = {'date': data_consulta, 'prefetch': False, 'dont_raise_exception': True}
        #     polissa = polissa_obj.browse(
        #         cursor, uid, step.sw_id.cups_polissa_id.id, context=ctx_on_date)
        #     if step.tipus_autoconsum in ["42", "43"] and polissa.autoconsumo == "00":
        res = True
    return res


def _cups_contract_has_gurb_cups(cursor, uid, pool, pol_id, context=None):
    if context is None:
        context = {}

    pol_obj = pool.get("giscedata.polissa")

    cups_id = pol_obj.read(cursor, uid, pol_id, ["cups"])["cups"][1]

    activated_gurb_states = [
        "comming_registration", "comming_modification",
        "comming_cancellation", "active", "atr_pending"
    ]
    sgc_obj = pool.get("som.gurb.cups")
    gurb_cups_id = sgc_obj.search(
        cursor, uid,
        [('cups_id', '=', cups_id), ("state", "in", activated_gurb_states)], context=context
    )

    return bool(gurb_cups_id)


def _is_m105_gurb_cancellation(step, gurb_cups):
    if not gurb_cups:
        return False

    gurb_cau = gurb_cups.gurb_cau_id.self_consumption_id.cau
    if not gurb_cau:
        return False

    for dades_cau in step.dades_cau:
        if dades_cau.cau == gurb_cau and dades_cau.tipus_subseccio == "0C":
            return True
    return False


def _is_m1_closable(cursor, uid, pool, sw, context=None):
    if context is None:
        context = {}

    step_m101_obj = pool.get("giscedata.switching.m1.01")
    step_m102_obj = pool.get("giscedata.switching.m1.02")

    step_m101 = step_m101_obj.search(cursor, uid, [("sw_id", "=", sw.id)], context=context)
    step_m101_auto = step_m101_obj.search(
        cursor, uid, [("sw_id", "=", sw.id), ("dades_cau", "!=", [])], context=context
    )
    step_m102_rebuig = step_m102_obj.search(
        cursor, uid, [("sw_id", "=", sw.id), ("rebuig", "=", True)], context=context
    )

    if step_m102_rebuig and (not step_m101 or step_m101_auto):
        return True

    if not step_m101_auto:
        return False

    if sw.step_id.name not in ["03", "04", "05"]:
        return False

    if sw.step_id.name == "05":
        step = step_m101_obj.browse(cursor, uid, step_m101_auto[0], context=context)
        return (step.sollicitudadm in ['S', 'A'] and step.canvi_titular == 'R') or step_m101_auto

    return True


def _is_case_cancellable(cursor, uid, pool, sw, context=None):
    if context is None:
        context = {}

    if (
        not sw
        or sw.proces_id.name not in _GURB_CANCEL_CASES
        or sw.step_id.name not in _GURB_CANCEL_CASES[sw.proces_id.name]
        or not _cups_contract_has_gurb_cups(cursor, uid, pool, sw.cups_polissa_id.id)
    ):
        return False

    if sw.proces_id.name == "M1":
        return _is_m1_closable(cursor, uid, pool, sw, context=context)

    return True


def _is_case_closable(cursor, uid, pool, sw, context=None):
    if context is None:
        context = {}

    if (
        not sw
        or sw.proces_id.name not in _GURB_CLOSE_CASES
        or sw.step_id.name not in _GURB_CLOSE_CASES[sw.proces_id.name]
        or not _cups_contract_has_gurb_cups(cursor, uid, pool, sw.cups_polissa_id.id)
    ):
        return False

    if sw.proces_id.name == "M1":
        return _is_m1_closable(cursor, uid, pool, sw, context=context)

    return True


class GiscedataSwitching(osv.osv):
    _inherit = "giscedata.switching"

    def importar_xml_post_hook(self, cursor, uid, sw_id, context=None):
        """
        Cancel and avoid activation of some cases if related contract has GURB category.
        """
        if context is None:
            context = {}

        sw_obj = self.pool.get("giscedata.switching")
        step_obj = self.pool.get("giscedata.switching.m1.05")
        sw = sw_obj.browse(cursor, uid, sw_id, context=context)

        if _is_case_cancellable(cursor, uid, self.pool, sw, context=context):
            msg = _("Cas cancel·lat per GURB")
            self.historize_msg(cursor, uid, sw.id, msg, context=context)
            sw_obj.write(cursor, uid, sw_id, {"state": "cancel"}, context=context)
            return _("Cas importat correctament.")
        elif _is_case_closable(cursor, uid, self.pool, sw, context=context):
            msg = _("Cas tancat per GURB")
            if sw.proces_id.name == "D1":
                step_obj = self.pool.get(sw.step_ids[-1].pas_id.split(",")[0])
            pas_id = int(sw.step_ids[-1].pas_id.split(",")[1])
            step_obj.write(
                cursor, uid, pas_id, {"notificacio_pendent": False}, context=context)
            self.historize_msg(cursor, uid, sw.id, msg, context=context)
            sw_obj.write(cursor, uid, sw_id, {"state": "done"}, context=context)
            if sw.step_id.name == "05" and sw.proces_id.name == "M1":
                return super(GiscedataSwitching, self).importar_xml_post_hook(
                    cursor, uid, sw_id, context=context
                )
            else:
                return _("Cas importat correctament.")
        else:
            return super(GiscedataSwitching, self).importar_xml_post_hook(
                cursor, uid, sw_id, context=context
            )


GiscedataSwitching()


class GiscedataSwitchingM1_01(osv.osv):
    _inherit = "giscedata.switching.m1.01"

    def generar_xml(self, cursor, uid, pas_id, context=None):
        if context is None:
            context = {}

        if isinstance(pas_id, (list, tuple)):
            pas_id = pas_id[0]
        pas = self.browse(cursor, uid, pas_id, context)

        sgc_obj = self.pool.get("som.gurb.cups")

        xml = super(GiscedataSwitchingM1_01, self).generar_xml(
            cursor, uid, pas_id, context=context
        )
        sw = pas.sw_id
        if sw and _cups_contract_has_gurb_cups(
            cursor, uid, self.pool, sw.cups_polissa_id.id, context=context
        ):
            gurb_cups_id = sgc_obj.search(
                cursor, uid, [('cups_id', '=', sw.cups_polissa_id.cups.id)], context=context)
            if gurb_cups_id:
                gurb_cups = sgc_obj.browse(cursor, uid, gurb_cups_id[0], context=context)
                gurb_cups.send_signal(['button_atr_pending'])
        return xml


GiscedataSwitchingM1_01()


class GiscedataSwitchingM1_02(osv.osv):
    _inherit = "giscedata.switching.m1.02"

    def create_from_xml(self, cursor, uid, sw_id, xml, context=None):
        if context is None:
            context = {}

        step_id = super(GiscedataSwitchingM1_02, self).create_from_xml(
            cursor, uid, sw_id, xml, context=context
        )

        sw_obj = self.pool.get("giscedata.switching")
        step_m101_obj = self.pool.get("giscedata.switching.m1.01")
        sw_step_header_obj = self.pool.get("giscedata.switching.step.header")
        sgc_obj = self.pool.get("som.gurb.cups")
        sw = sw_obj.browse(cursor, uid, sw_id, context=context)

        if sw and _cups_contract_has_gurb_cups(
            cursor, uid, self.pool, sw.cups_polissa_id.id, context=context
        ):
            gurb_cups_id = sgc_obj.search(
                cursor, uid, [('cups_id', '=', sw.cups_polissa_id.cups.id)], context=context)
            if sw.rebuig and gurb_cups_id:
                gurb_cups = sgc_obj.browse(cursor, uid, gurb_cups_id[0], context=context)
                gurb_cups.send_signal(['button_reject_atr'])

            canvi_titular_ss = step_m101_obj.search(cursor, uid, [
                ('sw_id', '=', sw.id),
                ('sollicitudadm', '=', 'S'),
                ('canvi_titular', '=', 'S')])
            if canvi_titular_ss and gurb_cups_id:
                gurb_cups = sgc_obj.browse(cursor, uid, gurb_cups_id[0], context=context)
                gurb_cups.send_signal(['button_confirm_atr'])
            else:
                step_m101_auto = step_m101_obj.search(
                    cursor,
                    uid,
                    [("sw_id", "=", sw.id), ("dades_cau", "!=", [])],
                    context=context
                )
                unidirectional_change = is_unidirectional_colective_autocons_change(
                    cursor, uid, self.pool, "giscedata.switching.m1.02", step_id, context=context
                )

                if step_m101_auto or unidirectional_change:
                    sw_step_header_id = self.read(cursor, uid, step_id, ['header_id'])[
                        'header_id'][0]
                    sw_step_header_obj.write(
                        cursor, uid, sw_step_header_id, {'notificacio_pendent': False}
                    )

        return step_id


GiscedataSwitchingM1_02()


class GiscedataSwitchingM1_03(osv.osv):
    _inherit = "giscedata.switching.m1.03"

    def create_from_xml(self, cursor, uid, sw_id, xml, context=None):
        if context is None:
            context = {}

        step_id = super(GiscedataSwitchingM1_03, self).create_from_xml(
            cursor, uid, sw_id, xml, context=context
        )

        sw_obj = self.pool.get("giscedata.switching")
        step_m101_obj = self.pool.get("giscedata.switching.m1.01")
        sw_step_header_obj = self.pool.get("giscedata.switching.step.header")
        sw = sw_obj.browse(cursor, uid, sw_id, context=context)

        if sw and _cups_contract_has_gurb_cups(
            cursor, uid, self.pool, sw.cups_polissa_id.id, context=context
        ):
            step_m101_auto = step_m101_obj.search(
                cursor,
                uid,
                [("sw_id", "=", sw.id), ("dades_cau", "!=", [])],
                context=context
            )
            unidirectional_change = is_unidirectional_colective_autocons_change(
                cursor, uid, self.pool, "giscedata.switching.m1.03", step_id, context=context
            )

            if step_m101_auto or unidirectional_change:
                sw_step_header_id = self.read(cursor, uid, step_id, ['header_id'])['header_id'][0]
                sw_step_header_obj.write(
                    cursor, uid, sw_step_header_id, {'notificacio_pendent': False}
                )

        return step_id


GiscedataSwitchingM1_03()


class GiscedataSwitchingM1_04(osv.osv):
    _inherit = "giscedata.switching.m1.04"

    def create_from_xml(self, cursor, uid, sw_id, xml, context=None):
        if context is None:
            context = {}

        step_id = super(GiscedataSwitchingM1_04, self).create_from_xml(
            cursor, uid, sw_id, xml, context=context
        )

        sw_obj = self.pool.get("giscedata.switching")
        step_m101_obj = self.pool.get("giscedata.switching.m1.01")
        sw_step_header_obj = self.pool.get("giscedata.switching.step.header")
        sw = sw_obj.browse(cursor, uid, sw_id, context=context)

        if sw and _cups_contract_has_gurb_cups(
            cursor, uid, self.pool, sw.cups_polissa_id.id, context=context
        ):
            step_m101_auto = step_m101_obj.search(
                cursor,
                uid,
                [("sw_id", "=", sw.id), ("dades_cau", "!=", [])],
                context=context
            )
            unidirectional_change = is_unidirectional_colective_autocons_change(
                cursor, uid, self.pool, "giscedata.switching.m1.04", step_id, context=context
            )

            if step_m101_auto or unidirectional_change:
                sw_step_header_id = self.read(cursor, uid, step_id, ['header_id'])['header_id'][0]
                sw_step_header_obj.write(
                    cursor, uid, sw_step_header_id, {'notificacio_pendent': False}
                )

        return step_id


GiscedataSwitchingM1_04()


class GiscedataSwitchingM1_05(osv.osv):
    _inherit = "giscedata.switching.m1.05"

    def create_from_xml(self, cursor, uid, sw_id, xml, context=None):
        if context is None:
            context = {}

        step_id = super(GiscedataSwitchingM1_05, self).create_from_xml(
            cursor, uid, sw_id, xml, context=context
        )

        sw_obj = self.pool.get("giscedata.switching")
        gurb_obj = self.pool.get("som.gurb.cau")
        sgc_obj = self.pool.get("som.gurb.cups")
        step_m101_obj = self.pool.get("giscedata.switching.m1.01")
        sw_step_header_obj = self.pool.get("giscedata.switching.step.header")
        sw = sw_obj.browse(cursor, uid, sw_id, context=context)

        if sw and _cups_contract_has_gurb_cups(
            cursor, uid, self.pool, sw.cups_polissa_id.id, context=context
        ):
            step = self.browse(cursor, uid, step_id, context=context)
            gurb_cups_id = sgc_obj.get_gurb_cups_from_sw_id(
                cursor, uid, sw_id, context=context
            )
            gurb_cups = (
                sgc_obj.browse(cursor, uid, gurb_cups_id, context=context)
                if gurb_cups_id else False
            )
            if _is_m105_gurb_cancellation(step, gurb_cups):
                sw_step_header_obj.write(
                    cursor, uid, step.header_id.id, {'notificacio_pendent': False}
                )
                cancellation_context = context.copy()
                cancellation_context["gurb_cancellation_confirmed"] = True
                sgc_obj.cancel_gurb_cups(
                    cursor, uid, gurb_cups_id, step.data_activacio,
                    context=cancellation_context
                )
                return step_id

            canvi_titular_traspas = step_m101_obj.search(cursor, uid, [
                ('sw_id', '=', sw.id),
                ('sollicitudadm', '=', 'S'),
                ('canvi_titular', '=', 'T')])
            if canvi_titular_traspas:
                gurb_cups_id = sgc_obj.search(
                    cursor, uid, [('cups_id', '=', sw.cups_polissa_id.cups.id)], context=context)
                if gurb_cups_id:
                    gurb_cups = sgc_obj.browse(cursor, uid, gurb_cups_id[0], context=context)
                    gurb_cups.send_signal(['button_confirm_atr'])
            else:
                search_params = [("sw_id", "=", sw.id), ("dades_cau", "!=", [])]
                step_m101_auto = step_m101_obj.search(cursor, uid, search_params, context=context)
                unidirectional_change = is_unidirectional_colective_autocons_change(
                    cursor, uid, self.pool, "giscedata.switching.m1.05", step_id, context=context
                )

                if step_m101_auto or unidirectional_change:
                    sw_step_header_id = self.read(cursor, uid, step_id, ['header_id'])[
                        'header_id'][0]
                    sw_step_header_obj.write(
                        cursor, uid, sw_step_header_id, {'notificacio_pendent': False}
                    )
                    data_activacio = xml.datos_activacion.fecha
                    gurb_obj.activate_gurb_from_m1_05(
                        cursor, uid, sw_id, data_activacio, context=context
                    )
        return step_id


GiscedataSwitchingM1_05()


class GiscedataSwitchingD1_01(osv.osv):
    _inherit = "giscedata.switching.d1.01"

    def create_from_xml(self, cursor, uid, sw_id, xml, context=None):
        if context is None:
            context = {}

        step_id = super(GiscedataSwitchingD1_01, self).create_from_xml(
            cursor, uid, sw_id, xml, context=context
        )

        sgc_obj = self.pool.get("som.gurb.cups")
        sw_obj = self.pool.get("giscedata.switching")
        sw_step_header_obj = self.pool.get("giscedata.switching.step.header")
        sw = sw_obj.browse(cursor, uid, sw_id, context=context)

        excluded_motiu_canvi = ["01", "02", "03", "09", "10"]

        if sw and _cups_contract_has_gurb_cups(
            cursor, uid, self.pool, sw.cups_polissa_id.id, context=context
        ) and sw.step_id.motiu_canvi not in excluded_motiu_canvi:
            sw_step_header_id = self.read(cursor, uid, step_id, ['header_id'])['header_id'][0]
            sw_step_header_obj.write(
                cursor, uid, sw_step_header_id, {'notificacio_pendent': False}
            )
            gurb_cups_id = sgc_obj.search(
                cursor, uid, [('cups_id', '=', sw.cups_polissa_id.cups.id)], context=context)
            if gurb_cups_id:
                gurb_cups = sgc_obj.browse(cursor, uid, gurb_cups_id[0], context=context)
                gurb_cups.send_signal(['button_atr_pending'])

        return step_id


GiscedataSwitchingD1_01()


class GiscedataSwitchingD1_02(osv.osv):
    _inherit = "giscedata.switching.d1.02"

    def create_from_xml(self, cursor, uid, sw_id, xml, context=None):
        if context is None:
            context = {}

        step_id = super(GiscedataSwitchingD1_02, self).create_from_xml(
            cursor, uid, sw_id, xml, context=context
        )

        sw_obj = self.pool.get("giscedata.switching")
        sw_step_header_obj = self.pool.get("giscedata.switching.step.header")
        sw = sw_obj.browse(cursor, uid, sw_id, context=context)

        if sw and _cups_contract_has_gurb_cups(
            cursor, uid, self.pool, sw.cups_polissa_id.id, context=context
        ):
            sw_step_header_id = self.read(cursor, uid, step_id, ['header_id'])['header_id'][0]
            sw_step_header_obj.write(
                cursor, uid, sw_step_header_id, {'notificacio_pendent': False}
            )

        return step_id


GiscedataSwitchingD1_02()


class GiscedataSwitchingC1_06(osv.osv):
    _inherit = "giscedata.switching.c1.06"

    def create_from_xml(self, cursor, uid, sw_id, xml, context=None):
        if context is None:
            context = {}
        step_id = super(GiscedataSwitchingC1_06, self).create_from_xml(
            cursor, uid, sw_id, xml, context=context
        )

        sgc_obj = self.pool.get("som.gurb.cups")
        sw_obj = self.pool.get("giscedata.switching")
        self.pool.get("giscedata.switching.step.header")
        sw = sw_obj.browse(cursor, uid, sw_id, context=context)

        if sw and _cups_contract_has_gurb_cups(
            cursor, uid, self.pool, sw.cups_polissa_id.id, context=context
        ):
            gurb_cups_id = sgc_obj.search(
                cursor, uid, [('cups_id', '=', sw.cups_polissa_id.cups.id)], context=context)
            if gurb_cups_id:
                gurb_cups = sgc_obj.browse(cursor, uid, gurb_cups_id[0], context=context)
                gurb_cups.send_signal(['button_coming_cancellation'])

        return step_id


GiscedataSwitchingC1_06()


class GiscedataSwitchingC2_06(osv.osv):
    _inherit = "giscedata.switching.c2.06"

    def create_from_xml(self, cursor, uid, sw_id, xml, context=None):
        if context is None:
            context = {}
        step_id = super(GiscedataSwitchingC2_06, self).create_from_xml(
            cursor, uid, sw_id, xml, context=context
        )

        sgc_obj = self.pool.get("som.gurb.cups")
        sw_obj = self.pool.get("giscedata.switching")
        self.pool.get("giscedata.switching.step.header")
        sw = sw_obj.browse(cursor, uid, sw_id, context=context)

        if sw and _cups_contract_has_gurb_cups(
            cursor, uid, self.pool, sw.cups_polissa_id.id, context=context
        ):
            gurb_cups_id = sgc_obj.search(
                cursor, uid, [('cups_id', '=', sw.cups_polissa_id.cups.id)], context=context)
            if gurb_cups_id:
                gurb_cups = sgc_obj.browse(cursor, uid, gurb_cups_id[0], context=context)
                gurb_cups.send_signal(['button_coming_cancellation'])

        return step_id


GiscedataSwitchingC2_06()


class GiscedataSwitchingHelpers(osv.osv):
    _inherit = 'giscedata.switching.helpers'

    def m105_acord_repartiment_autoconsum(self, cursor, uid, sw_id, context=None):
        if context is None:
            context = {}

        sw_obj = self.pool.get('giscedata.switching')
        conf_obj = self.pool.get('res.config')
        sw_step_header_obj = self.pool.get("giscedata.switching.step.header")
        gurb_obj = self.pool.get("som.gurb.cau")
        wz_crear_mc_obj = self.pool.get('giscedata.polissa.crear.contracte')

        sw = sw_obj.browse(cursor, uid, sw_id, context=context)
        if (
            sw.proces_id.name == "M1"
            and sw.step_id.name == "05"
            and _cups_contract_has_gurb_cups(cursor, uid, self.pool, sw.cups_polissa_id.id)
        ):
            polissa = sw.cups_polissa_id
            step_obj = self.pool.get("giscedata.switching.m1.05")
            step_id = int(sw.step_ids[-1].pas_id.split(",")[1])
            step = step_obj.browse(cursor, uid, step_id, context=context)
            vals = {}

            self.activar_canvis_autoconsum_from_m1(
                cursor, uid, sw_id, polissa.id, step, vals, context=context
            )

            if vals.get('tipus_subseccio') and polissa.tipus_subseccio != vals['tipus_subseccio']:
                polissa.send_signal('modcontractual')
                polissa.write(vals)

                ctx = {'active_id': polissa.id}
                ctx.update({'activacio_from_atr': context.get('activacio_from_atr', False)})
                params = {'duracio': context.get('periode_modcon', 'actual'), 'accio': 'nou'}

                wz_id = wz_crear_mc_obj.create(cursor, uid, params, ctx)
                wiz = wz_crear_mc_obj.browse(cursor, uid, wz_id, ctx)
                res_wiz = wz_crear_mc_obj.onchange_duracio(
                    cursor, uid, [wz_id], step.data_activacio, wiz.duracio, ctx
                )

                update_if_same_date = int(
                    conf_obj.get(cursor, uid, 'sw_m1_update_if_same_date', '1')
                )
                if res_wiz.get('warning', False) and not update_if_same_date:
                    info = _(
                        u"Hem trobat un error amb les dates al crear la "
                        u"modificació contractual de la pòlissa '{polissa_name}' "
                        u"pel cas '{cas_sw}'. Data activació '{data_activacio}'. "
                        u"{warning_title}: {warning_message}. "
                        u"AQUEST CANVI JA HA ESTAT ACTIVAT?"
                    ).format(**{
                        'polissa_name': polissa.name,
                        'cas_sw': sw.name,
                        'data_activacio': step.data_activacio,
                        'warning_title': res_wiz['warning']['title'],
                        'warning_message': res_wiz['warning']['message']
                    })
                    polissa.send_signal('undo_modcontractual')
                    return (_(u'ERROR'), info)
                elif (
                    res_wiz.get('warning', False)
                    and update_if_same_date
                    and polissa.modcontractual_activa
                    and polissa.modcontractual_activa.data_inici == step.data_activacio
                ):
                    wiz.write({'accio': 'modificar'})

                wiz.write({
                    'data_final': res_wiz['value']['data_final'] or '',
                    'data_inici': step.data_activacio,
                })
                wiz.action_crear_contracte(ctx)

        res = super(GiscedataSwitchingHelpers, self).m105_acord_repartiment_autoconsum(
            cursor, uid, sw_id, context=context
        )

        if (
            sw.proces_id.name == "M1"
            and sw.step_id.name == "05"
            and _cups_contract_has_gurb_cups(cursor, uid, self.pool, sw.cups_polissa_id.id)
        ):
            step_obj = self.pool.get("giscedata.switching.m1.05")
            step_id = int(sw.step_ids[-1].pas_id.split(",")[1])

            step = step_obj.browse(cursor, uid, step_id, context=context)
            sgc_obj = self.pool.get("som.gurb.cups")
            gurb_cups_id = sgc_obj.get_gurb_cups_from_sw_id(
                cursor, uid, sw_id, context=context
            )
            gurb_cups = (
                sgc_obj.browse(cursor, uid, gurb_cups_id, context=context)
                if gurb_cups_id else False
            )
            if _is_m105_gurb_cancellation(step, gurb_cups):
                sw_step_header_obj.write(
                    cursor, uid, step.header_id.id, {'notificacio_pendent': False}
                )
                # Import already routed this step to cancellation.
                return res

            data_activacio = step_obj.read(
                cursor, uid, step_id, ["data_activacio"])["data_activacio"]

            gurb_obj.activate_gurb_from_m1_05(
                cursor, uid, sw_id, data_activacio, context=context
            )
            sw_step_header_id = step_obj.read(cursor, uid, step_id, ['header_id'])['header_id'][0]
            sw_step_header_obj.write(
                cursor, uid, sw_step_header_id, {'notificacio_pendent': False}
            )

        return res


GiscedataSwitchingHelpers()


class GiscedataSwitchingM2_05(osv.osv):
    _inherit = "giscedata.switching.m2.05"

    def _atr_cups_match_gurb_cups(self, cursor, uid, step, gurb_cups):
        """Returns True if the step's dades_cau contains the same CAU as the GURB cups' self consumption CAU."""  # noqa: E501
        if not gurb_cups.gurb_cau_id.self_consumption_id.cau:
            return False

        if step.dades_cau:
            for dades_cau in step.dades_cau:
                if dades_cau.cau == gurb_cups.gurb_cau_id.self_consumption_id.cau:
                    return True
        return False

    def create_from_xml(self, cursor, uid, sw_id, xml, context=None):
        if context is None:
            context = {}

        step_id = super(GiscedataSwitchingM2_05, self).create_from_xml(
            cursor, uid, sw_id, xml, context=context
        )

        sw_obj = self.pool.get("giscedata.switching")
        gurb_obj = self.pool.get("som.gurb.cau")
        gurb_cups_obj = self.pool.get("som.gurb.cups")
        sw_step_header_obj = self.pool.get("giscedata.switching.step.header")
        sw = sw_obj.browse(cursor, uid, sw_id, context=context)

        if sw and _cups_contract_has_gurb_cups(
            cursor, uid, self.pool, sw.cups_polissa_id.id, context=context
        ):

            step = self.browse(cursor, uid, step_id, context=context)

            gurb_cups_id = gurb_cups_obj.get_gurb_cups_from_sw_id(
                cursor, uid, sw_id, context=context
            )
            gurb_cups = gurb_cups_obj.browse(cursor, uid, gurb_cups_id, context=context)

            # Si l'autoconsum del GURB coincideix amb el CAU de la dada_cau del pas, no es notifica
            # i no es processen les accions de GURB, ja que el canvi és només per l'autoconsum i
            # no afecta a la resta de potència contractada.
            if not self._atr_cups_match_gurb_cups(cursor, uid, step, gurb_cups):
                return step_id

            # GURB Leaving Codes
            if step.motiu_modificacio == "06":
                gurb_cups_obj.cancel_gurb_cups(
                    cursor, uid, gurb_cups_id, step.data_activacio, context=context
                )
            # GURB Possible contractual change Codes
            elif step.motiu_modificacio == "02":
                gurb_cups_obj.activate_or_modify_gurb_cups(
                    cursor, uid, gurb_cups_id, step.data_activacio, context=context
                )
            # GURB Activation Codes
            elif step.motiu_modificacio in ["04", "15", "19"]:
                data_activacio = xml.datos_activacion.fecha
                gurb_obj.activate_gurb_from_m1_05(
                    cursor, uid, sw_id, data_activacio, context=context
                )

            # Don't notify if GURB
            sw_step_header_id = self.read(cursor, uid, step_id, ['header_id'])['header_id'][0]
            sw_step_header_obj.write(
                cursor, uid, sw_step_header_id, {'notificacio_pendent': False}
            )

        return step_id


GiscedataSwitchingM2_05()
