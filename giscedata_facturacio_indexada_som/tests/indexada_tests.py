# -*- coding: utf-8 -*-
from __future__ import absolute_import
from destral import testing
from destral.patch import PatchNewCursors
from destral.transaction import Transaction
from expects import *
from ..tarifes import *
from numbers import Integral

HOLIDAYS = [
    # 2017
    date(2021, 1, 1),
    date(2021, 5, 1),
    date(2021, 8, 15),
    date(2021, 10, 12),
    date(2021, 11, 1),
    date(2021, 12, 6),
    date(2021, 12, 8),
    date(2021, 12, 25),
]

TARIFFS = {
    '2.0TD': (Tarifa20TD, Tarifa20TDPoolSOM),
    '3.0TD': (Tarifa30TD, Tarifa30TDPoolSOM),
    '6.1TD': (Tarifa61TD, Tarifa61TDPoolSOM),
    '3.0TDVE': (Tarifa30TDVE, Tarifa30TDVEPoolSOM),
    '6.1TDVE': (Tarifa61TDVE, Tarifa61TDVEPoolSOM),
}


class IndexadaSOMTest(testing.OOTestCase):
    ''' Test indexed SOM tariffs '''

    def get_object_reference_browse(self, cursor, uid, module, reference):
        imd_obj = self.openerp.pool.get('ir.model.data')
        model, oid = imd_obj.get_object_reference(cursor, uid, module, reference)
        return self.openerp.pool.get(model).simple_browse(cursor, uid, oid)

    def get_contract_id(self, cursor, uid, xml_id='polissa_tarifa_018'):
        imd_obj = self.openerp.pool.get('ir.model.data')
        contract_obj = self.openerp.pool.get('giscedata.polissa')

        try:
            return imd_obj.get_object_reference(cursor, uid, 'giscedata_polissa', xml_id)[1]
        except ValueError:
            contract_ids = contract_obj.search(cursor, uid, [], limit=1)
            if contract_ids:
                return contract_ids[0]
            self.fail('Missing demo contract for test fixture: {0}'.format(xml_id))

    def crear_modcon(self, cursor, uid, polissa_id, ini, fi):
        '''Creates a modcon in contract'''
        pool = self.openerp.pool
        polissa_obj = pool.get('giscedata.polissa')
        pol = polissa_obj.simple_browse(cursor, uid, polissa_id)
        pol.send_signal(['modcontractual'])
        wz_crear_mc_obj = pool.get('giscedata.polissa.crear.contracte')

        ctx = {'active_id': polissa_id}
        params = {'duracio': 'nou'}

        wz_id_mod = wz_crear_mc_obj.create(cursor, uid, params, ctx)
        wiz_mod = wz_crear_mc_obj.simple_browse(cursor, uid, wz_id_mod, ctx)
        wz_crear_mc_obj.onchange_duracio(
            cursor, uid, [wz_id_mod], wiz_mod.data_inici, wiz_mod.duracio,
            ctx
        )
        wiz_mod.write({
            'data_inici': ini,
            'data_final': fi
        })
        wiz_mod.action_crear_contracte(ctx)

    def test_facturador_get_tarifa_class(self):
        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user

            facturador_obj = self.openerp.pool.get('giscedata.facturacio.facturador')
            tarifa_obj = self.openerp.pool.get('giscedata.polissa.tarifa')
            contract_obj = self.openerp.pool.get('giscedata.polissa')
            contract_id = self.get_contract_id(cursor, uid)

            contract_obj.send_signal(cursor, uid, [contract_id], ['validar', 'contracte'])

            # Test all available DSO access fare
            for tariff_name in TARIFFS:
                tariff_id = tarifa_obj.search(
                    cursor, uid, [('name', '=', tariff_name)]
                )[0]

                contract_obj.write(
                    cursor, uid, [contract_id],
                    {'tarifa': tariff_id, 'mode_facturacio': 'atr'}
                )

                self.crear_modcon(cursor, uid, contract_id, '2021-06-01', '2021-12-31')
                contracte = contract_obj.simple_browse(cursor, uid, contract_id)
                modcontractual = contracte.modcontractual_activa

                tariff_class_atr = facturador_obj.get_tarifa_class(modcontractual)
                expect(tariff_class_atr).to(be(TARIFFS[tariff_name][0]))

                contract_obj.write(cursor, uid, [contract_id], {'mode_facturacio': 'index'})
                self.crear_modcon(cursor, uid, contract_id, '2021-06-01', '2021-12-31')

                modcontractual = modcontractual.browse()[0]
                tariff_class_index = facturador_obj.get_tarifa_class(modcontractual)
                expect(tariff_class_index).to(be(TARIFFS[tariff_name][1]))

    def test_facturador_versions_de_preus(self):
        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user

            facturador_obj = self.openerp.pool.get('giscedata.facturacio.facturador')
            contract_obj = self.openerp.pool.get('giscedata.polissa')
            pricelist_obj = self.openerp.pool.get('product.pricelist')
            version_obj = self.openerp.pool.get('product.pricelist.version')
            contract_id = self.get_contract_id(cursor, uid)

            pricelist_id = contract_obj.read(
                cursor, uid, contract_id, ['llista_preu']
            )['llista_preu'][0]

            version_id = version_obj.search(cursor, uid, [
                ('pricelist_id', '=', pricelist_id),
                ('date_start', '<=', '2021-12-31'),
                '|',
                ('date_end', '>=', '2021-06-01'),
                ('date_end', '=', False),
            ])[0]

            contract_obj.write(cursor, uid, [contract_id], {'mode_facturacio': 'index'})
            contract_obj.send_signal(cursor, uid, [contract_id], ['validar', 'contracte'])

            context = {'llista_preu': pricelist_id}
            preus = facturador_obj.versions_de_preus(
                cursor, uid, contract_id, '2021-06-01', '2021-06-30', context=context
            )

            for version, productes in preus.items():
                expect(productes).to(have_key('k'))
                expect(productes).to(have_key('d'))
                expect(productes).to(have_key('fe'))
                expect(productes).to(have_key('imu'))
                expect(productes).to(have_key('omie'))
                expect(productes).to(have_key('pc'))
                expect(productes).to(have_key('fe'))
                expect(productes).to(have_key('atr'))
                if pricelist_obj.simple_browse(
                        cursor, uid, pricelist_id).indexed_formula == u'Indexada Península':
                    expect(productes).to(have_key('h'))

            contract_obj.write(cursor, uid, [contract_id], {'mode_facturacio': 'atr'})
            self.crear_modcon(cursor, uid, contract_id, '2021-06-01', '2021-12-31')
            preus = facturador_obj.versions_de_preus(
                cursor, uid, contract_id, '2021-06-01', '2021-06-30', context=context
            )

            for version, productes in preus.items():
                expect(productes).to(be_an(Integral))
                expect(productes).to(equal(version_id))

    def base_indexada_phf_formula_test(self, indexed_formula, geom_zone):
        imd_obj = self.openerp.pool.get('ir.model.data')
        contract_obj = self.openerp.pool.get('giscedata.polissa')
        pricelist_obj = self.openerp.pool.get('product.pricelist')
        index_formula_obj = self.openerp.pool.get('giscemisc.facturacio.indexed.formula')
        fact_obj = self.openerp.pool.get('giscedata.facturacio.factura')
        lot_obj = self.openerp.pool.get('giscedata.facturacio.lot')
        clot_obj = self.openerp.pool.get('giscedata.facturacio.contracte_lot')
        conf_obj = self.openerp.pool.get('res.config')
        validacio_o = self.openerp.pool.get("giscedata.facturacio.validation.warning.template")

        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user
            contract_id = imd_obj.get_object_reference(
                cursor, uid, 'giscedata_polissa', 'polissa_tarifa_018')[1]
            conf_obj.set(cursor, uid, "allow_negative_consume", 1)

            # Setegem la GeomZone
            contract = contract_obj.simple_browse(cursor, uid, contract_id)
            contract.cups.id_municipi.subsistema_id.write({'geom_zone': geom_zone})
            # Canviem la fòrmula indexada de la llista de preus
            pricelist_id = contract_obj.read(
                cursor, uid, contract_id, ['llista_preu']
            )['llista_preu'][0]
            index_formula_id = index_formula_obj.search(cursor, uid, [
                ('name', '=', indexed_formula)
            ])[0]
            pricelist_obj.write(cursor, uid, pricelist_id, {'indexed_formula': index_formula_id})

            # Configurem algunes variables
            conf_obj.set(cursor, uid, "inici_final_use_lot", 0)

            # Creem lots de facturacio
            lot_obj.crear_lots_mensuals(cursor, uid, 2021)
            lot_id = lot_obj.search(cursor, uid, [('name', '=', '06/2021')], limit=1)[0]

            vids = validacio_o.search(cursor, uid, [('method', 'like', 'coef_version')])
            validacio_o.write(cursor, uid, vids, {'active': False})

            # Activem el contracte. Les dades que te de demo ja son correctes (si, increible).
            # Fins i tot les lectures
            contract_obj.write(cursor, uid, contract_id, {
                'lot_facturacio': lot_id,
                'mode_facturacio': 'index',
                'coeficient_k': 1,
                'coeficient_d': 0.5
            })
            contract_obj.send_signal(cursor, uid, [contract_id], ['validar', 'contracte'])

            # Intentem valida i facturar a traves del lot de facturacio per facturar el mes 05
            # Validacio
            contracte_lot_id = clot_obj.search(cursor, uid, [('polissa_id', '=', contract_id),
                                                             ('lot_id', '=', lot_id)])
            self.assertEqual(len(contracte_lot_id), 1)
            contracte_lot_id = contracte_lot_id[0]
            clot_obj.write(cursor, uid, contracte_lot_id, {'state': 'obert'})
            lot_obj.write(cursor, uid, lot_id, {'state': 'obert'})
            with PatchNewCursors():
                clot_obj.wkf_obert(cursor, uid, [contracte_lot_id], {'from_lot': False})
            clot_info = clot_obj.read(cursor, uid, contracte_lot_id, [])
            self.assertEqual(clot_info['state'], "obert")
            self.assertIn("V017", clot_info['status'])

            clot_obj.write(cursor, uid, [contracte_lot_id], {'skip_validation': True})
            with PatchNewCursors():
                clot_obj.wkf_obert(cursor, uid, [contracte_lot_id], {'from_lot': False})
            clot_info = clot_obj.read(cursor, uid, contracte_lot_id, [])
            self.assertEqual(clot_info['state'], "facturar")

            # Facturacio
            with PatchNewCursors():
                clot_obj.facturar(cursor, uid, [contracte_lot_id])
            clot_info = clot_obj.read(cursor, uid, contracte_lot_id, [])
            self.assertEqual(clot_info['state'], "facturat")

            # Comprovem la factura creada
            factura_id = fact_obj.search(cursor, uid, [('lot_facturacio', '=', lot_id)])
            invoice = fact_obj.browse(cursor, uid, factura_id)[0]

            consum_p1 = 10.0
            consum_p2 = 20.0
            consum_p3 = 30.0
            linies_energia = {
                'P1': {
                    'quantity': consum_p1,
                    'multi': 1,
                    # 'price_unit_multi': 0.027378+0.105740,
                    'cargos_price_subtotal': (consum_p1 * 0.105740) - 0.01,
                    'transporte_price_subtotal': consum_p1 * 0.004720,
                    'distribucion_price_subtotal': consum_p1 * 0.022658,
                    'price_unit_cargos': 0.105740,
                    'price_unit_transporte': 0.004720,
                    'price_unit_distribucion': 0.022658,
                    'product_id': self.get_object_reference_browse(
                        cursor, uid, "giscedata_polissa", "p1_e_tarifa_20TD"
                    ).product_id
                },
                'P2': {
                    'quantity': consum_p2,
                    'multi': 1,
                    # 'price_unit_multi': 0.020624+0.021148,
                    'cargos_price_subtotal': (consum_p2 * 0.021148) + 0.01,
                    'transporte_price_subtotal': consum_p2 * 0.003548,
                    'distribucion_price_subtotal': consum_p2 * 0.017076,
                    'price_unit_cargos': 0.021148,
                    'price_unit_transporte': 0.003548,
                    'price_unit_distribucion': 0.017076,
                    'product_id': self.get_object_reference_browse(
                        cursor, uid, "giscedata_polissa", "p2_e_tarifa_20TD"
                    ).product_id
                },
                'P3': {
                    'quantity': consum_p3,
                    'multi': 1,
                    # 'price_unit_multi': 0.000714+0.005287,
                    'cargos_price_subtotal': consum_p3 * 0.005287,
                    'transporte_price_subtotal': consum_p3 * 0.000155,
                    'distribucion_price_subtotal': consum_p3 * 0.000559,
                    'price_unit_cargos': 0.005287,
                    'price_unit_transporte': 0.000155,
                    'price_unit_distribucion': 0.000559,
                    'product_id': self.get_object_reference_browse(
                        cursor, uid, "giscedata_polissa", "p3_e_tarifa_20TD"
                    ).product_id
                },
            }
            potencia_p1 = 4.600
            potencia_p2 = 4.600
            ndies = 30
            linies_potencia = {
                'P1': {
                    'quantity': potencia_p1,
                    'multi': ndies,
                    # 'price_unit_multi': 0.064300912+0.019733773,
                    'cargos_price_subtotal': (ndies * potencia_p1 * 0.019733773) + 0.01,
                    'transporte_price_subtotal': ndies * potencia_p1 * 0.011372874,
                    'distribucion_price_subtotal': ndies * potencia_p1 * 0.052928038,
                    'price_unit_cargos': 0.019733773,
                    'price_unit_transporte': 0.011372874,
                    'price_unit_distribucion': 0.052928038,
                    'product_id': self.get_object_reference_browse(
                        cursor, uid, "giscedata_polissa", "p1_p_tarifa_20TD"
                    ).product_id
                },
                'P2': {
                    'quantity': potencia_p2,
                    'multi': ndies,
                    # 'price_unit_multi': 0.002633233+0.001269121,
                    'cargos_price_subtotal': ndies * potencia_p2 * 0.001269121,
                    'transporte_price_subtotal': ndies * potencia_p2 * 0.000236332,
                    'distribucion_price_subtotal': ndies * potencia_p2 * 0.002396901,
                    'price_unit_cargos': 0.001269121,
                    'price_unit_transporte': 0.000236332,
                    'price_unit_distribucion': 0.002396901,
                    'product_id': self.get_object_reference_browse(
                        cursor, uid, "giscedata_polissa", "p2_p_tarifa_20TD"
                    ).product_id
                },
            }

            self.assertEqual(len(invoice.linies_energia), 3)
            for le in invoice.linies_energia:
                expected_vals = linies_energia[le.product_id.name]
                for k, v in expected_vals.items():
                    if "_subtotal" in k:
                        v = round(v, 2)
                    elif "price_unit" in k:
                        v = round(v, 6)
                    elif "quantity" in k:
                        v = round(v, 3)
                    self.assertEqual(
                        getattr(le, k),
                        v,
                        msg=u"Fail on field '{0}' of {3}:\nExpected:\t{1}\nGot:\t\t{2}".format(
                            k, v, getattr(le, k), le.name
                        )
                    )

            self.assertEqual(len(invoice.linies_generacio), 0)
            i_linies_autoconsumida = [la for la in invoice.linia_ids if la.tipus == "autoconsum"]
            self.assertEqual(len(i_linies_autoconsumida), 0)
            i_linies_gen_neta = [lgn for lgn in invoice.linia_ids if lgn.tipus == "generacio_neta"]
            self.assertEqual(len(i_linies_gen_neta), 0)

            self.assertEqual(len(invoice.linies_potencia), 2)
            for lp in invoice.linies_potencia:
                expected_vals = linies_potencia[lp.product_id.name]
                for k, v in expected_vals.items():
                    if "_subtotal" in k:
                        v = round(v, 2)
                    elif "price_unit" in k:
                        v = round(v, 6)
                    elif "quantity" in k:
                        v = round(v, 3)
                    self.assertEqual(
                        getattr(lp, k),
                        v,
                        msg=u"Fail on field '{0}' of {3}:\nExpected:\t{1}\nGot:\t\t{2}".format(
                            k, v, getattr(lp, k), lp.name
                        )
                    )

            self.assertEqual(len(invoice.linies_reactiva), 0)

            # Check lectures
            self.assertEqual(len(invoice.lectures_energia_ids), 9)
            lectures_check = {
                'AE': {
                    'num': 3,
                    'find': {
                        '2.0TD (P1)': {
                            'lect_actual': consum_p1,
                            'consum': consum_p1,
                        }
                    }
                },
                'R1': {
                    'num': 3,
                },
                'R4': {
                    'num': 3,
                },
            }
            for magn, info in lectures_check.items():
                expected_num = info['num']
                lectures_magn = [x for x in invoice.lectures_energia_ids if x.magnitud == magn]
                self.assertEqual(len(lectures_magn), expected_num)
                to_check = info.get('find', {})
                for lect in lectures_magn:
                    if to_check.get(lect.name):
                        for k, v in to_check.get(lect.name).items():
                            self.assertEqual(getattr(lect, k), v)
            self.assertEqual(len(invoice.lectures_potencia_ids), 2)

    def test_indexada_phf_peninsula_2024(self):
        self.base_indexada_phf_formula_test('Indexada Península 2024', '1')

    def test_indexada_phf_balears_2024(self):
        self.base_indexada_phf_formula_test('Indexada Balears 2024', '2')

    def test_indexada_phf_canaries_2024(self):
        self.base_indexada_phf_formula_test('Indexada Canàries 2024', '3')

    def test_indexada_phf_esmasa(self):
        self.base_indexada_phf_formula_test('Indexada ESMASA', '1')

    def test_indexada_phf_periodes(self):
        self.base_indexada_phf_formula_test('Indexada Periodes', '1')
