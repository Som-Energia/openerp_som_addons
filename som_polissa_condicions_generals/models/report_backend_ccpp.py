# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals, division
from report_backend.report_backend import ReportBackend, report_browsify
from report_puppeteer.report_puppeteer import PuppeteerParser
from datetime import datetime
from gestionatr.defs import TABLA_9
from giscedata_facturacio.report.utils import get_atr_price, get_comming_atr_price
from tools.translate import _
from giscedata_polissa.report.utils import localize_period
from som_indexada.utils import get_fs_from_k_change

CONTRACT_TYPES = dict(TABLA_9)

# def clean_text(text):
#     return text or ''


class ReportBackendCondicionsParticulars(ReportBackend):
    _source_model = "giscedata.polissa"
    _name = "report.backend.condicions.particulars"

    def _get_price_context(self, ctx):
        price_ctx = ctx.copy()
        if price_ctx.get('date') and hasattr(price_ctx['date'], 'strftime'):
            price_ctx['date'] = price_ctx['date'].strftime('%Y-%m-%d')
        return price_ctx

    def _get_coeficient_k_from_pricelist(self, cursor, uid, polissa, ctx, coeficient_id):
        if polissa.coeficient_k:
            return polissa.coeficient_k / 1000

        pricelist_id = ctx.get('force_pricelist') or (
            polissa.llista_preu and polissa.llista_preu.id)
        if not pricelist_id:
            return False

        price_ctx = self._get_price_context(ctx)
        price_ctx['pricelist_base_price'] = 0.0
        price = self.pool.get('product.pricelist').price_get(
            cursor, uid, [pricelist_id], coeficient_id, 1, context=price_ctx
        ).get(pricelist_id, False)
        if price is False or price is None:
            return False
        return price

    def _get_coeficient_k_for_pricelist(self, fs_data, dades_tarifa, default_coeficient_k_untaxed):
        if not fs_data:
            return default_coeficient_k_untaxed

        k_old = fs_data.get('k_old', False)
        k_new = fs_data.get('k_new', False)
        if k_old is False and k_new is False:
            return default_coeficient_k_untaxed

        if k_old is False or k_old is None:
            k_old = k_new
        if k_new is False or k_new is None:
            k_new = k_old

        date_start = dades_tarifa.get('date_start', False)
        if date_start and datetime.strptime(date_start, '%Y-%m-%d') > datetime.today():
            return (k_new or 0.0) / 1000

        return (k_old or 0.0) / 1000

    # _decimals = {
    #     ('potencia', 'potencies_contractades'): 0,
    # }

    def get_lang(self, cursor, uid, record_id, context=None):
        if context is None:
            context = {}

        pol_obj = self.pool.get("giscedata.polissa")
        lang = pol_obj.browse(cursor, uid, record_id, context=context).titular.lang
        if context.get("lead") and context.get("lang"):
            lang = context.get("lang")
        return lang

    def get_pas01(self, cursor, uid, pol, context=None):
        sw_obj = self.pool.get("giscedata.switching")
        m1_id = context.get("m1_id")
        cas = sw_obj.browse(cursor, uid, m1_id)
        for step_id in cas.step_ids:
            proces_name = step_id.proces_id.name
            step_name = step_id.step_id.name
            if proces_name == "M1" and step_name == "01":
                return step_id
        return None

    # quan el cridem des del 01 fet la lògica a l'altre report perquè també sigui la que toca
    @report_browsify
    def get_data(self, cursor, uid, pol, context=None):
        if context is None:
            context = {}
        if context.get("m1_id", False):
            pas01 = self.get_pas01(cursor, uid, pol, context)
        else:
            pas01 = False

        data = {
            "titular": self.get_titular_data(cursor, uid, pol, pas01, context=context),
            "potencies": self.get_potencies_data(cursor, uid, pol, pas01, context=context),
            "polissa": self.get_polissa_data(cursor, uid, pol, context=context),
            "cups": self.get_cups_data(cursor, uid, pol, context=context),
            "prices": self.get_prices_data(cursor, uid, pol, context=context),
        }
        if data["prices"].get("is_social_tariff"):
            vat = "ES" + data["titular"]["client_vat"]
            enterprise = self.pool.get("res.partner").is_enterprise_vat(vat)
            data["social"] = "foundation_form" if enterprise else "domestic"
        return data

    def get_titular_data(self, cursor, uid, pol, pas01, context=None):
        if context is None:
            context = {}

        res = {}
        if pas01:
            m101_obj = self.pool.get("giscedata.switching.m1.01")
            pas_id = pas01.pas_id.split(",")[1]
            pas_id = int(pas_id)
            pas = m101_obj.browse(cursor, uid, pas_id)
            dades_client = pas.dades_client
            dades_envio = pas.direccio_notificacio
            es_ct_subrogacio = pas.sollicitudadm == "S" and pas.canvi_titular == "S"
        else:
            dades_client = False
            dades_envio = False
            es_ct_subrogacio = False

        res['client_name'] = dades_client.name if es_ct_subrogacio and dades_client else pol.titular.name  # noqa: E501
        client_vat = dades_client.vat if es_ct_subrogacio and dades_client else pol.titular.vat  # noqa: E501
        res['client_vat'] = client_vat.replace('ES', '')
        direccio_titular = dades_client.address[0] if es_ct_subrogacio and dades_client else pol.titular.address[0]  # noqa: E501
        direccio_envio = dades_envio if es_ct_subrogacio and dades_envio else pol.direccio_notificacio  # noqa: E501
        res['diferent'] = (direccio_envio != direccio_titular)
        res['street'] = direccio_titular.street or ''
        res['zip'] = direccio_titular.zip or ''
        res['city'] = direccio_titular.city or ''
        res['state'] = direccio_titular.state_id.name or ''
        res['country'] = direccio_titular.country_id.name or ''
        res['email'] = direccio_titular.email or ''
        res['mobile'] = direccio_titular.mobile or ''
        res['phone'] = direccio_titular.phone or ''
        res['diferent'] = (direccio_envio != direccio_titular)
        res['name_envio'] = direccio_envio.name or ''
        res['street_envio'] = direccio_envio.street or ''
        res['zip_envio'] = direccio_envio.zip or ''
        res['city_envio'] = direccio_envio.city or ''
        res['state_envio'] = direccio_envio.state_id.name or ''
        res['country_envio'] = direccio_envio.country_id.name or ''
        res['email_envio'] = direccio_envio.email or ''
        res['mobile_envio'] = direccio_envio.mobile or ''
        res['phone_envio'] = direccio_envio.phone or ''
        data_firma = datetime.today()
        res['sign_date'] = localize_period(data_firma, pol.titular.lang)
        payment_type = getattr(pol, 'tipo_pago', False)
        res['is_recurrent_card_payment'] = bool(
            payment_type and payment_type.code == 'COBRAMENT_RECURRENT_TARGETA'
        )
        res['bank'] = False if res['is_recurrent_card_payment'] else (
            pas.bank if es_ct_subrogacio else pol.bank or False
        )
        iban = res['bank'] and res['bank'].printable_iban[5:] or ''
        creditcard = res['is_recurrent_card_payment'] and getattr(pol, 'creditcard', False) or False
        masked_number = creditcard and creditcard.masked_number or ''
        res['printable_iban'] = iban[-4:]
        res['printable_card_number'] = masked_number[-4:]
        res['lang'] = pol.titular.lang
        if context.get("lead") and context.get("lang"):
            res['lang'] = context.get("lang")

        return res

    def get_potencies_data(self, cursor, uid, pol, pas01, context=None):
        res = {}
        if pas01:
            m101_obj = self.pool.get("giscedata.switching.m1.01")
            pas_id = pas01.pas_id.split(",")[1]
            pas_id = int(pas_id)
            pas = m101_obj.browse(cursor, uid, pas_id)
            es_canvi_tecnic = pas.sollicitudadm == "N"
        else:
            es_canvi_tecnic = False
        pots = pas.pot_ids if es_canvi_tecnic else pol.potencies_periode
        res['autoconsum'] = pas.tipus_autoconsum if es_canvi_tecnic else pol.tipus_subseccio
        if res['autoconsum']:
            cups_obj = self.pool.get("giscedata.cups.ps")
            res['autoconsum'] = cups_obj.get_auto_tipus_subseccio_description(
                cursor, uid, res['autoconsum'], pol.titular.lang)
        res['es_canvi_tecnic'] = es_canvi_tecnic
        periodes = []
        for i in range(0, 6):
            if i < len(pots):
                periode = pots[i].potencia
            else:
                periode = False
            periodes.append((i + 1, periode))

        if pol.tarifa_codi == "2.0TD":
            periodes[2] = periodes[1]
            periodes[1] = False
        res['periodes'] = periodes

        return res

    def get_polissa_data(self, cursor, uid, pol, context=None):
        context = context or {}

        pol_o = self.pool.get('giscedata.polissa')
        llista_preu_o = self.pool.get('product.pricelist')
        imd_obj = self.pool.get('ir.model.data')
        res = {}
        res['data_final'] = pol.modcontractual_activa.data_final or ''
        res['data_inici'] = pol.data_alta or ''
        res['name'] = pol.name
        res['state'] = pol.state
        res['lead'] = context.get('lead', False)
        res['auto'] = pol.tipus_subseccio
        res['contract_type'] = CONTRACT_TYPES[pol.contract_type]
        res['tarifa'] = pol.tarifa_codi
        res['data_baixa'] = pol.data_baixa
        # res['fiscal_position'] = pol.fiscal_position
        res['potencia_max'] = pol.potencia
        res['mode_facturacio'] = pol.mode_facturacio
        res['mode_facturacio_calculat'] = pol.mode_facturacio
        res['data_renovacio'] = self._get_first_day_next_quarter()

        res['te_assignacio_gkwh'] = pol.te_assignacio_gkwh

        # context['potencia_anual'] = True
        # context['sense_agrupar'] = True
        res['periodes_energia'] = sorted(pol.tarifa.get_periodes(context=context).keys())
        res['periodes_potencia'] = sorted(pol.tarifa.get_periodes('tp', context=context).keys())

        polissa_categ_obj = self.pool.get('giscedata.polissa.category')
        polissa_categ_id = imd_obj.get_object_reference(
            cursor, uid, 'som_polissa', 'categ_tarifa_empresa'
        )[1]
        pol_categ = polissa_categ_obj.browse(cursor, uid, polissa_categ_id)
        if pol_categ in pol.category_id:
            res['is_business'] = True
        else:
            res['is_business'] = False

        if pol.state == 'esborrany':
            res['modcon_pendent_indexada'] = False
            res['modcon_pendent_periodes'] = False
            res['modcon_pendent_auvi'] = False
        elif pol.state != 'esborrany' and not res['lead']:
            res['last_modcon_state'] = pol.modcontractuals_ids[0].state
            res['last_modcon_facturacio'] = pol.modcontractuals_ids[0].mode_facturacio
            res['last_modcon_auvi'] = pol.modcontractuals_ids[0].te_auvidi
            res['modcon_pendent_indexada'] = res['last_modcon_state'] == 'pendent' and res['last_modcon_facturacio'] == 'index'  # noqa: E501
            res['modcon_pendent_periodes'] = res['last_modcon_state'] == 'pendent' and res['last_modcon_facturacio'] == 'atr'  # noqa: E501
            res['modcon_pendent_auvi'] = res['last_modcon_state'] == 'pendent' and res['last_modcon_auvi']  # noqa: E501

        use_modcon_pricelist = not context.get('ignore_modcon_pricelist', False)
        has_some_modcon = res['modcon_pendent_indexada'] or res['modcon_pendent_periodes']
        if use_modcon_pricelist and has_some_modcon:
            res['pricelist'] = pol.modcontractuals_ids[0].llista_preu
            res['mode_facturacio_calculat'] = pol.modcontractuals_ids[0].mode_facturacio
        elif pol.llista_preu:
            res['pricelist'] = pol.llista_preu
        else:
            tarifes_ids = llista_preu_o.search(cursor, uid, [])
            res['pricelist'] = pol_o.escull_llista_preus(
                cursor, uid, pol.id, tarifes_ids, context=context)

        if context.get('tarifa_provisional', False):
            res['tarifa_mostrar'] = 'Tarifa Períodes Empresa'
        else:
            res['tarifa_mostrar'] = res['pricelist'].nom_comercial or res['pricelist'].name

        if res['pricelist']:
            res['pricelist'] = res['pricelist'].id

        res['te_tarifa_periodes'] = res['mode_facturacio_calculat'] == 'atr'

        return res

    def _get_first_day_next_quarter(self):
        today = datetime.today()
        current_quarter = ((today.month - 1) // 3) + 1
        if current_quarter == 4:
            year = today.year + 1
            month = 1
        else:
            year = today.year
            month = (current_quarter * 3) + 1
        return datetime(year, month, 1).strftime('%d/%m/%Y')

    def get_cups_data(self, cursor, uid, pol, context=None):
        res = {}
        res['direccio'] = pol.cups.direccio
        res['provincia'] = pol.cups.id_provincia.name
        res['country'] = pol.cups.id_provincia.country_id.name
        res['name'] = pol.cups.name
        res['cnae'] = pol.cnae.name
        res['ref_catastral'] = pol.cups.ref_catastral or ''
        res['ref_dist'] = pol.ref_dist or ''
        res['cnae_des'] = pol.cnae.descripcio
        res['distri'] = pol.cups.distribuidora_id.name
        res['tensio'] = pol.tensio or ''

        return res

    def get_mostra_auvi(self, cursor, uid, pol, context=None):
        res = False
        if pol.state == 'esborrany' and pol.te_auvidi:
            # Pol esborrany amb AUVI
            res = True
        elif pol.state != 'esborrany' and not context.get('lead', False):
            # Pol activa
            last_modcon_state = pol.modcontractuals_ids[0].state
            last_modcon_facturacio = pol.modcontractuals_ids[0].mode_facturacio
            last_modcon_auvi = pol.modcontractuals_ids[0].te_auvidi
            modcon_pendent_periodes = last_modcon_state == 'pendent' and last_modcon_facturacio == 'atr'  # noqa: E501
            modcon_pendent_auvi = last_modcon_state == 'pendent' and last_modcon_auvi
            modcon_pendent_quit_auvi = last_modcon_state == 'pendent' \
                and pol.te_auvidi and not pol.modcontractuals_ids[0].te_auvidi

            if (not pol.te_auvidi and not modcon_pendent_auvi) \
                    or (pol.te_auvidi and (modcon_pendent_periodes or modcon_pendent_quit_auvi)):
                res = False
            elif (pol.te_auvidi and not modcon_pendent_periodes and not modcon_pendent_quit_auvi) \
                    or modcon_pendent_auvi:
                res = True
        return res

    def get_pauvi(self, cursor, uid, sgpol, context, ctx):
        imd_obj = self.pool.get('ir.model.data')
        fp_obj = self.pool.get('account.fiscal.position')
        pricelist_index = sgpol.servei_generacio_id.llista_preu_venda_id
        if not pricelist_index:
            return 0.0

        fp_k_id = sgpol.polissa_id.fiscal_position_id \
            if sgpol.polissa_id.fiscal_position_id else ctx.get('force_fiscal_position', False)
        if fp_k_id:
            fp_k = fp_obj.browse(cursor, uid, fp_k_id)
        else:
            fp_k = False
        poduct_pauvi_id = imd_obj.get_object_reference(
            cursor, uid, 'giscedata_facturacio_indexada_som', 'product_auvi_som'
        )[1]

        pauvi = pricelist_index.get_atr_price(
            tipus='', product_id=poduct_pauvi_id, fiscal_position=fp_k,
            with_taxes=False)[0]
        return pauvi

    def get_auvi_data(self, cursor, uid, pol, context=None, ctx=None):
        res = {}
        sgpol_obj = self.pool.get('giscedata.servei.generacio.polissa')
        auvi = self.get_mostra_auvi(cursor, uid, pol, context=context)
        auvi_pauvi = 0.0
        auvi_name = ""
        auvi_percent = 0.0
        if self.get_mostra_auvi(cursor, uid, pol, context=context):
            today_str = datetime.today().strftime("%Y-%m-%d")
            sgpol_ids = sgpol_obj.search(cursor, uid, [
                ('polissa_id', '=', pol.id),
                ('cups_name', '=', pol.cups.name),
                '|',
                ('data_sortida', '=', False),
                ('data_sortida', '>', today_str),
                '|',
                '&',
                ('data_inici', '!=', False),
                ('data_inici', '<=', today_str),
                '&',
                ('data_inici', '=', False),
                ('data_incorporacio', '<=', today_str),
            ])
            if len(sgpol_ids) > 0:
                sgpol = sgpol_obj.browse(cursor, uid, sgpol_ids[0])
                auvi_percent = sgpol.percentatge or 0.0
                auvi_name = sgpol.servei_generacio_id.name
                auvi_pauvi = self.get_pauvi(cursor, uid, sgpol, context, ctx)

        res = {
            'auvi': auvi,
            'auvi_pauvi': auvi_pauvi,
            'auvi_name': auvi_name,
            'auvi_percent': auvi_percent,
        }
        return res

    def get_prices_data(self, cursor, uid, pol, context=None):  # noqa: C901
        context = context or {}
        res = {}
        lead = context.get('lead')
        dict_preus_tp_potencia = False
        dict_preus_tp_energia = False
        omie_obj = self.pool.get('giscedata.monthly.price.omie')
        pol_obj = self.pool.get('giscedata.polissa')
        cfg_obj = self.pool.get('res.config')
        imd_obj = self.pool.get('ir.model.data')
        prod_obj = self.pool.get("product.product")
        pricelist_obj = self.pool.get('product.pricelist')
        fp_obj = self.pool.get('account.fiscal.position')
        polissa = pol_obj.browse(cursor, uid, pol.id)
        if context.get('tarifa_provisional', False):
            dict_preus_tp_energia = context.get('tarifa_provisional')['preus_provisional_energia']
            if context.get('tarifa_provisional', False):
                if context['tarifa_provisional'].get('preus_provisional_potencia'):
                    dict_preus_tp_potencia = context['tarifa_provisional']['preus_provisional_potencia']  # noqa: E501

        res['dict_preus_tp_energia'] = dict_preus_tp_energia
        res['dict_preus_tp_potencia'] = dict_preus_tp_potencia

        ctx = {'date': datetime.today()}
        modcon_pendent_indexada = False
        modcon_pendent_periodes = False
        use_modcon_pricelist = not context.get('ignore_modcon_pricelist', False)
        if use_modcon_pricelist and pol.state != 'esborrany':
            ultima_modcon = pol.modcontractuals_ids[0]
            modcon_pendent_indexada = ultima_modcon.state == 'pendent' and \
                ultima_modcon.mode_facturacio == 'index'
            modcon_pendent_periodes = ultima_modcon.state == 'pendent' and \
                ultima_modcon.mode_facturacio == 'atr'
            if modcon_pendent_indexada or modcon_pendent_periodes:
                ctx.update({'force_pricelist': pol.modcontractuals_ids[0].llista_preu.id})
        if polissa.data_baixa:
            ctx = {'date': datetime.strptime(polissa.data_baixa, '%Y-%m-%d')}
        if not use_modcon_pricelist and pol.llista_preu:
            # Include future versions of the current list, independently of modcons.
            ctx['force_pricelist'] = pol.llista_preu.id
        if not pol.llista_preu:
            tarifes_a_mostrar = []
            if dict_preus_tp_potencia:
                tarifes_a_mostrar = [dict_preus_tp_potencia]
        else:
            tarifes_a_mostrar = get_comming_atr_price(cursor, uid, polissa, ctx)
        tarifes_a_mostrar if isinstance(tarifes_a_mostrar, list) else [tarifes_a_mostrar]
        if polissa.state == 'esborrany':
            if not polissa.llista_preu:
                tarifes_ids = pricelist_obj.search(cursor, uid, [])
                pricelist_id = pol_obj.escull_llista_preus(
                    cursor, uid, pol.id, tarifes_ids, context=context)
            else:
                pricelist_id = polissa.llista_preu
            ctx.update({'force_pricelist': pricelist_id.id})
            tarifes_a_mostrar = get_comming_atr_price(cursor, uid, polissa, ctx)

        def _get_fp_k(_ctx):
            fp_k_id = polissa.fiscal_position_id.id if pol.fiscal_position_id else _ctx.get(
                'force_fiscal_position', False)
            if fp_k_id:
                return fp_obj.browse(cursor, uid, fp_k_id)
            return False

        coeficient_id = imd_obj.get_object_reference(
            cursor, uid, 'giscedata_facturacio_indexada', 'product_factor_k'
        )[1]
        fs_data = get_fs_from_k_change(cursor, uid, pol, context)
        coeficient_k_untaxed = self._get_coeficient_k_from_pricelist(
            cursor, uid, polissa, ctx, coeficient_id
        )
        if coeficient_k_untaxed is False:
            coeficient_k_untaxed = (pol.coeficient_k + pol.coeficient_d) / 1000
        if fs_data and fs_data.get('k_new', False) is not False:
            coeficient_k_untaxed = fs_data['k_new'] / 1000

        start_date_iva_10 = cfg_obj.get(
            cursor, uid, 'charge_iva_10_percent_when_start_date', '2026-03-22'
        )
        end_date_iva_10 = cfg_obj.get(
            cursor, uid, 'charge_iva_10_percent_end_date', '2026-06-30'
        )
        iva_10_active = eval(cfg_obj.get(
            cursor, uid, 'charge_iva_10_percent_when_available', '0'
        ))
        today_str = datetime.today().strftime("%Y-%m-%d")

        social_price = self._social_pricelist(cursor, uid, polissa, ctx)
        if social_price:
            from som_tarifa_social.social_discount import SocialDiscount
            discount = SocialDiscount(self.pool, cursor, uid)
            res['is_social_tariff'] = True
            pending = modcon_pendent_indexada or modcon_pendent_periodes
            target = ultima_modcon if pending else polissa

        res['pricelists'] = []
        for dades_tarifa in tarifes_a_mostrar:
            text_vigencia = ''
            pricelist = {}
            ctx_pricelist = ctx.copy()

            if (not pol.modcontractual_activa.data_final and not (modcon_pendent_indexada or modcon_pendent_indexada)) and dades_tarifa['date_end']:  # noqa: E501
                text_vigencia = _(u"(vigents fins al {})").format(
                    datetime.strptime(dades_tarifa['date_end'], '%Y-%m-%d').strftime('%d/%m/%Y'))
            elif dades_tarifa['date_end'] and dades_tarifa['date_start']:
                text_vigencia = _(u"(vigents fins al {})").format(
                    (datetime.strptime(dades_tarifa['date_end'], '%Y-%m-%d')).strftime('%d/%m/%Y'))
            elif dades_tarifa['date_start'] and datetime.strptime(dades_tarifa['date_start'], '%Y-%m-%d') > datetime.today():  # noqa: E501
                text_vigencia = _(u"(vigents a partir del {})").format(
                    datetime.strptime(dades_tarifa['date_start'], '%Y-%m-%d').strftime('%d/%m/%Y'))
                ctx_pricelist.update({'date': datetime.strptime(
                    dades_tarifa['date_start'], '%Y-%m-%d')})
            pricelist['text_vigencia'] = text_vigencia

            try:
                omie_mon_price_45 = omie_obj.has_to_charge_10_percent_requeriments_oficials(
                    cursor, uid, datetime.strftime(datetime.today(), "%Y-%m-%d"), pol.potencia)
            except Exception:
                omie_mon_price_45 = False
            pricelist['omie_mon_price_45'] = omie_mon_price_45

            text_impostos = ''
            if not pol.fiscal_position_id and not lead:
                if iva_10_active and pol.potencia <= 10 and today_str >= start_date_iva_10 and today_str <= end_date_iva_10:  # noqa: E501
                    fp_id = imd_obj.get_object_reference(
                        cursor, uid, 'som_polissa_condicions_generals', 'fp_iva_reduit')[1]
                    ctx_pricelist.update({'force_fiscal_position': fp_id, 'iva10': True})
            tax_context = ctx_pricelist.copy()
            tax_context['dont_raise_exception'] = True
            simple_taxes = pol_obj.get_simplified_taxes(
                cursor, uid, pol.id, context=tax_context)
            iva_str = 'IVA' if 'IVA' in simple_taxes else 'IGIC'
            ie_percent_str = "{:.2f}".format(
                simple_taxes['IE'] * 100).rstrip('0').rstrip('.').replace('.', ',')
            text_impostos = " ({} {:.0f}%, IE {}%)".format(
                iva_str,
                simple_taxes[iva_str] * 100,
                ie_percent_str
            )

            pricelist['text_impostos'] = text_impostos

            periodes_energia = sorted(pol.tarifa.get_periodes(context=context).keys())
            periodes_potencia = sorted(pol.tarifa.get_periodes('tp', context=context).keys())

            ctx_pricelist['potencia_anual'] = True
            ctx_pricelist['sense_agrupar'] = True
            ctx_pricelist['pricelist_base_price'] = 0.0  # Dummy base price to avoid error
            power_prices = {}
            for p in periodes_potencia:
                power_prices[p] = get_atr_price(
                    cursor, uid, pol, p, 'tp', ctx_pricelist, with_taxes=True
                )[0]
            pricelist['power_prices'] = power_prices

            power_prices_untaxed = {}
            for p in periodes_potencia:
                power_prices_untaxed[p] = get_atr_price(
                    cursor, uid, pol, p, 'tp', ctx_pricelist, with_taxes=False
                )[0]
            pricelist['power_prices_untaxed'] = power_prices_untaxed

            energy_prices = {}
            for p in periodes_energia:
                energy_prices[p] = get_atr_price(
                    cursor, uid, pol, p, 'te', ctx_pricelist, with_taxes=True
                )[0]
            pricelist['energy_prices'] = energy_prices

            energy_prices_untaxed = {}
            for p in periodes_energia:
                energy_prices_untaxed[p] = get_atr_price(
                    cursor, uid, pol, p, 'te', ctx_pricelist, with_taxes=False
                )[0]
            pricelist['energy_prices_untaxed'] = energy_prices_untaxed

            generation_prices = {}
            for p in periodes_energia:
                generation_prices[p] = get_atr_price(
                    cursor, uid, pol, p, 'gkwh', ctx_pricelist, with_taxes=True
                )[0]
            pricelist['generation_prices'] = generation_prices

            generation_prices_untaxed = {}
            for p in periodes_energia:
                generation_prices_untaxed[p] = get_atr_price(
                    cursor, uid, pol, p, 'gkwh', ctx_pricelist, with_taxes=False
                )[0]
            pricelist['generation_prices_untaxed'] = generation_prices_untaxed

            pricelist['price_auto'] = get_atr_price(
                cursor, uid, pol, periodes_energia[0], 'ac', ctx_pricelist, with_taxes=True
            )[0]
            pricelist['price_auto_untaxed'] = get_atr_price(
                cursor, uid, pol, periodes_energia[0], 'ac', ctx_pricelist, with_taxes=False
            )[0]

            coeficient_k_untaxed_pricelist = self._get_coeficient_k_from_pricelist(
                cursor, uid, polissa, ctx_pricelist, coeficient_id
            )
            if coeficient_k_untaxed_pricelist is False:
                coeficient_k_untaxed_pricelist = coeficient_k_untaxed

            coeficient_k_untaxed_pricelist = self._get_coeficient_k_for_pricelist(
                fs_data, dades_tarifa, coeficient_k_untaxed_pricelist
            )
            pricelist['coeficient_k_untaxed'] = coeficient_k_untaxed_pricelist
            fp_k = _get_fp_k(ctx_pricelist)
            pricelist['coeficient_k'] = prod_obj.add_taxes(
                cursor, uid, coeficient_id, coeficient_k_untaxed_pricelist, fp_k,
                direccio_pagament=polissa.direccio_pagament, titular=polissa.titular,
                context=context,
            )

            if social_price and not dict_preus_tp_energia:
                price_date = ctx_pricelist['date'].strftime('%Y-%m-%d')
                pricelist['social_discount_eur_kwh'] = discount.amount(
                    social_price, target.tarifa, target.mode_facturacio, price_date, price_date,
                    manual_k=fs_data or target.coeficient_k,
                )
            res['pricelists'].append(pricelist)

        coeficient_k = False
        ctx_global = ctx.copy()
        if not pol.fiscal_position_id and not lead:
            if iva_10_active and pol.potencia <= 10 and today_str >= start_date_iva_10 and today_str <= end_date_iva_10:  # noqa: E501
                fp_id = imd_obj.get_object_reference(
                    cursor, uid, 'som_polissa_condicions_generals', 'fp_iva_reduit'
                )[1]
                ctx_global.update({'force_fiscal_position': fp_id, 'iva10': True})
        fp_k = _get_fp_k(ctx_global)
        res['mostra_indexada'] = False
        if (polissa.mode_facturacio == 'index' and not modcon_pendent_periodes) or modcon_pendent_indexada:  # noqa: E501
            res['mostra_indexada'] = True
            if coeficient_k_untaxed == 0:
                if modcon_pendent_indexada:
                    pricelist_index = pol.modcontractuals_ids[0].llista_preu
                elif pol.llista_preu:
                    pricelist_index = pol.llista_preu
                else:
                    tarifes_ids = pricelist_obj.search(cursor, uid, [])
                    pricelist_index = pol_obj.escull_llista_preus(
                        cursor, uid, pol.id, tarifes_ids, context=context)

                coeficient_k_untaxed = pricelist_index.get_atr_price(
                    tipus='', product_id=coeficient_id, fiscal_position=fp_k,
                    with_taxes=False)[0]
                coeficient_k = pricelist_index.get_atr_price(
                    tipus='', product_id=coeficient_id, fiscal_position=fp_k,
                    with_taxes=True)[0]
            else:
                coeficient_k = prod_obj.add_taxes(
                    cursor, uid, coeficient_id, coeficient_k_untaxed, fp_k,
                    direccio_pagament=polissa.direccio_pagament, titular=polissa.titular,
                    context=context,
                )
        res['coeficient_k_untaxed'] = coeficient_k_untaxed
        res['coeficient_k'] = coeficient_k

        # AUVI
        auvi_data = self.get_auvi_data(cursor, uid, pol, context, ctx)
        res.update(auvi_data)

        return res

    def _social_pricelist(self, cursor, uid, pol, price_context):
        """Use the printed price, not the category of the still-active contract."""
        pol_obj = self.pool.get("giscedata.polissa")
        if not hasattr(pol_obj, "mapping_tarifa_social"):
            return None
        price_id = price_context.get("force_pricelist") or (pol.llista_preu and pol.llista_preu.id)
        if price_id in pol_obj.mapping_tarifa_social(cursor, uid).values():
            return self.pool.get("product.pricelist").browse(cursor, uid, price_id)
        return None


ReportBackendCondicionsParticulars()


PuppeteerParser(
    'report.report_condicions_particulars',
    'report.backend.condicions.particulars',
    'som_polissa_condicions_generals/report/condicions_particulars_puppeteer.mako',
    params={}
)
