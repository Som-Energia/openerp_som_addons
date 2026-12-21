# -*- coding: utf-8 -*-
from __future__ import absolute_import
from destral import testing
from destral.transaction import Transaction
from expects import *
from giscedata_facturacio_indexada_som.tarifes import *
from ..tarifes import *
from numbers import Integral
import csv
import tools
import base64
from tempfile import NamedTemporaryFile
from addons import get_module_resource

HOLIDAYS = [
    # 2017
    date(2017, 1, 1),
    date(2017, 5, 1),
    date(2017, 8, 15),
    date(2017, 10, 12),
    date(2017, 11, 1),
    date(2017, 12, 6),
    date(2017, 12, 8),
    date(2017, 12, 25),
]

TARIFFS = {
    '2.0A': (Tarifa20A, Tarifa20APoolSOM),
    '2.0DHA': (Tarifa20DHA, Tarifa20DHAPoolSOM),
    '2.1A': (Tarifa21A, Tarifa21APoolSOM),
    '2.1DHA': (Tarifa21DHA, Tarifa21DHAPoolSOM),
    '3.0A': (Tarifa30A, Tarifa30APoolSOM),
    '3.1A': (Tarifa31A, Tarifa31APoolSOM),
    '3.1A LB': (Tarifa31ALB, Tarifa31ALBPoolSOM),
    '6.1A': (Tarifa61A, Tarifa61APoolSOM)
}


class IndexadaSOMTest(testing.OOTestCase):
    ''' Test indexed SOM tariffs '''

    def get_contract_id(self, cursor, uid, xml_id='polissa_0001'):
        imd_obj = self.openerp.pool.get('ir.model.data')
        return imd_obj.get_object_reference(cursor, uid, 'giscedata_polissa', xml_id)[1]

    def get_esios_token(self):
        try:
            return tools.config['esios_token']
        except KeyError:
            self.skipTest('Missing esios_token test configuration')

    def set_indexed_formula(self, cursor, uid, pricelist_id, formula_xml_id):
        imd_obj = self.openerp.pool.get('ir.model.data')
        pricelist_obj = self.openerp.pool.get('product.pricelist')
        formula_id = imd_obj.get_object_reference(
            cursor, uid, 'giscedata_facturacio_indexada_som', formula_xml_id
        )[1]
        pricelist_obj.write(cursor, uid, [pricelist_id], {'indexed_formula': formula_id})
        return pricelist_obj.browse(cursor, uid, pricelist_id).indexed_formula.name

    def crear_modcon(self, cursor, uid, polissa_id, ini, fi):
        '''Creates a modcon in contract'''
        pool = self.openerp.pool
        polissa_obj = pool.get('giscedata.polissa')
        pol = polissa_obj.browse(cursor, uid, polissa_id)
        pol.send_signal(['modcontractual'])
        wz_crear_mc_obj = pool.get('giscedata.polissa.crear.contracte')

        ctx = {'active_id': polissa_id}
        params = {'duracio': 'nou'}

        wz_id_mod = wz_crear_mc_obj.create(cursor, uid, params, ctx)
        wiz_mod = wz_crear_mc_obj.browse(cursor, uid, wz_id_mod, ctx)
        wz_crear_mc_obj.onchange_duracio(
            cursor, uid, [wz_id_mod], wiz_mod.data_inici, wiz_mod.duracio,
            ctx
        )
        wiz_mod.write({
            'data_inici': ini,
            'data_final': fi
        })
        wiz_mod.action_crear_contracte(ctx)

    def get_curve(self):
        curve = []

        for day_num in range(1, 32):
            day = copy.copy([])
            for hour in range(0, 24):
                # pylint: disable=round-builtin
                day.append(round(day_num * 1.0 + (hour / 100.0), 2))
            day.append(0.0)
            curve.append(day)
        return curve

    def assert_audit_csv_row(self, tariff, key, expected):
        with NamedTemporaryFile(mode='r') as audit_file:
            tariff.dump_audit_data(key, audit_file.name)
            row = next(csv.reader(audit_file, delimiter=';'))
        self.assertEqual(row, expected)

    def assert_curve_audit(self, tariff, curve):
        start = curve.start_date.strftime('%Y-%m-%d') + ' 01'
        end = curve.end_date.strftime('%Y-%m-%d') + ' 24'
        audit = tariff.get_audit_data('curve')
        self.assertEqual(audit[0], (start, 0.001, curve.file_version, ''))
        self.assertEqual(audit[-1], (end, 0.03123, curve.file_version, ''))
        self.assert_audit_csv_row(tariff, 'curve', [start, '0.001', curve.file_version, ''])

    def test_facturador_get_tarifa_class(self):
        facturador_obj = self.openerp.pool.get(
            'giscedata.facturacio.facturador'
        )
        tarifa_obj = self.openerp.pool.get(
            'giscedata.polissa.tarifa'
        )

        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user

            contract_obj = self.openerp.pool.get('giscedata.polissa')
            modcontractual_obj = self.openerp.pool.get('giscedata.polissa.modcontractual')
            contract_index_id = self.get_contract_id(cursor, uid)
            contract_atr_id = self.get_contract_id(cursor, uid, 'polissa_0002')
            amendment_ids = []
            for contract_id, mode in ((contract_atr_id, 'atr'), (contract_index_id, 'index')):
                contract = contract_obj.browse(cursor, uid, contract_id)
                contract.write({'mode_facturacio': mode, 'mode_facturacio_generacio': 'atr'})
                contract.send_signal(['validar', 'contracte'])
                amendment_ids.append(contract.modcontractual_activa.id)

            for tariff_name in TARIFFS:
                tariff_id = tarifa_obj.search(
                    cursor, uid, [('name', '=', tariff_name)]
                )[0]
                modcontractual_obj.write(cursor, uid, amendment_ids, {'tarifa': tariff_id})
                amendments = modcontractual_obj.browse(cursor, uid, amendment_ids)
                for amendment, expected_class in zip(amendments, TARIFFS[tariff_name]):
                    self.assertIs(facturador_obj.get_tarifa_class(amendment), expected_class)

    def test_facturador_versions_de_preus(self):
        facturador_obj = self.openerp.pool.get(
            'giscedata.facturacio.facturador'
        )
        self.openerp.install_module(
            'giscedata_tarifas_pagos_capacidad_20170101'
        )
        self.openerp.install_module(
            'giscedata_tarifas_peajes_20170101'
        )
        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user

            contract_obj = self.openerp.pool.get('giscedata.polissa')
            pricelist_version_obj = self.openerp.pool.get('product.pricelist.version')
            imd_obj = self.openerp.pool.get('ir.model.data')
            contract_index_id = self.get_contract_id(cursor, uid)
            contract_atr_id = self.get_contract_id(cursor, uid, 'polissa_0002')

            pricelist_id = imd_obj.get_object_reference(
                cursor, uid, 'giscedata_facturacio',
                'pricelist_tarifas_electricidad'
            )[1]
            self.set_indexed_formula(
                cursor, uid, pricelist_id, 'indexed_formula_peninsula_som'
            )

            for contract_id in (contract_index_id, contract_atr_id):
                contract_obj.send_signal(cursor, uid, [contract_id], ['validar', 'contracte'])
                self.crear_modcon(cursor, uid, contract_id, '2017-01-01', '2017-12-31')

            context = {'llista_preu': pricelist_id}
            preus = facturador_obj.versions_de_preus(
                cursor, uid, contract_index_id, '2017-01-01', '2017-01-31',
                context
            )

            self.assertTrue(preus)
            for productes in preus.values():
                expect(productes).to(have_key('k'))
                expect(productes).to(have_key('d'))
                expect(productes).to(have_key('fe'))
                expect(productes).to(have_key('imu'))
                expect(productes).to(have_key('omie'))
                expect(productes).to(have_key('pc'))
                expect(productes).to(have_key('atr'))
                expect(productes).to(have_key('h'))

            preus = facturador_obj.versions_de_preus(
                cursor, uid, contract_atr_id, '2017-01-01', '2017-01-31',
                context
            )

            self.assertTrue(preus)
            for version_date, productes in preus.items():
                version_ids = pricelist_version_obj.search(cursor, uid, [
                    ('pricelist_id', '=', pricelist_id),
                    ('date_start', '<=', version_date),
                    '|', ('date_end', '=', False), ('date_end', '>=', version_date),
                ], context={'active_test': False})
                expect(productes).to(be_an(Integral))
                self.assertIn(productes, version_ids)

    def test_phf(self):
        token = self.get_esios_token()

        facturador_obj = self.openerp.pool.get(
            'giscedata.facturacio.facturador'
        )
        self.openerp.install_module(
            'giscedata_tarifas_pagos_capacidad_20170101'
        )
        self.openerp.install_module(
            'giscedata_tarifas_peajes_20170101'
        )
        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user

            contract_obj = self.openerp.pool.get('giscedata.polissa')
            imd_obj = self.openerp.pool.get('ir.model.data')

            # gets contract 0001
            contract_id_index = self.get_contract_id(cursor, uid)

            pricelist_id = imd_obj.get_object_reference(
                cursor, uid, 'giscedata_facturacio',
                'pricelist_tarifas_electricidad'
            )[1]

            contract_obj.send_signal(
                cursor, uid, [contract_id_index], ['validar', 'contracte']
            )
            self.crear_modcon(
                cursor, uid, contract_id_index, '2017-01-01', '2017-12-31'
            )

            context = {'llista_preu': pricelist_id}
            versions = facturador_obj.versions_de_preus(
                cursor, uid, contract_id_index, '2017-01-01', '2017-01-31',
                context
            )

            curve_data = self.get_curve()
            curve = Curve(datetime(2017, 1, 1))
            curve.load(curve_data)

            consums = {
                'activa': {'2017-01-01': curve_data},
                'reactiva': {'P1': 2}
            }
            tarifa = Tarifa20APoolSOM(
                consums, {},
                '2017-01-01', '2017-01-31',
                facturacio=1, facturacio_potencia='icp',
                data_inici_periode='2017-01-01',
                data_final_periode='2017-01-31',
                potencies_contractades={'P1': 4.6},
                versions=versions,
                holidays=HOLIDAYS,
                esios_token=token,
                audit=['pmd', 'curve', 'pc3_ree']
            )

            getattr(tarifa, tarifa.phf_function)(
                curve, date(2017, 1, 1)
            )

            # test component
            tarifa.factura_energia()
            assert tarifa.code == '2.0A'
            tarifa.termes['activa']

            self.assert_curve_audit(tarifa, curve)

            # PMD
            pmd_audit = tarifa.get_audit_data('pmd')
            prmncur = Prmncur("C2_prmncur_20170101_20170131", token)
            expected_pmd = prmncur.get_audit_data()
            self.assertEqual(pmd_audit[0], expected_pmd[0])
            self.assertEqual(pmd_audit[-1], expected_pmd[-1])
            self.assert_audit_csv_row(
                tarifa, 'pmd',
                ['2017-01-01 01', str(expected_pmd[0][1]), prmncur.file_version, '']
            )

    def test_phf_peninsula(self):
        token = self.get_esios_token()

        facturador_obj = self.openerp.pool.get(
            'giscedata.facturacio.facturador'
        )
        self.openerp.install_module(
            'giscedata_tarifas_pagos_capacidad_20170101'
        )
        self.openerp.install_module(
            'giscedata_tarifas_peajes_20170101'
        )
        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user

            contract_obj = self.openerp.pool.get('giscedata.polissa')
            imd_obj = self.openerp.pool.get('ir.model.data')

            # gets contract 0001
            contract_id_index = self.get_contract_id(cursor, uid)

            pricelist_id = imd_obj.get_object_reference(
                cursor, uid, 'giscedata_facturacio',
                'pricelist_tarifas_electricidad'
            )[1]

            formula_name = self.set_indexed_formula(
                cursor, uid, pricelist_id, 'indexed_formula_peninsula_som'
            )

            contract_obj.send_signal(
                cursor, uid, [contract_id_index], ['validar', 'contracte']
            )
            self.crear_modcon(
                cursor, uid, contract_id_index, '2017-01-01', '2017-12-31'
            )

            context = {'llista_preu': pricelist_id}
            versions = facturador_obj.versions_de_preus(
                cursor, uid, contract_id_index, '2017-01-01', '2017-01-31',
                context
            )

            curve_data = self.get_curve()
            curve = Curve(datetime(2017, 1, 1))
            curve.load(curve_data)

            consums = {
                'activa': {'2017-01-01': curve_data},
                'reactiva': {'P1': 2}
            }
            tarifa = Tarifa20APoolSOM(
                consums, {},
                '2017-01-01', '2017-01-31',
                facturacio=1, facturacio_potencia='icp',
                data_inici_periode='2017-01-01',
                data_final_periode='2017-01-31',
                potencies_contractades={'P1': 4.6},
                versions=versions,
                holidays=HOLIDAYS,
                esios_token=token,
                audit=['pmd', 'curve'],
                indexed_formula=formula_name
            )

            getattr(tarifa, tarifa.phf_function)(
                curve, date(2017, 1, 1)
            )

            # test component
            tarifa.factura_energia()
            assert tarifa.code == '2.0A'

            self.assert_curve_audit(tarifa, curve)

    def test_phf_balears(self):
        facturador_obj = self.openerp.pool.get(
            'giscedata.facturacio.facturador'
        )
        self.openerp.install_module(
            'giscedata_tarifas_pagos_capacidad_20220101'
        )
        self.openerp.install_module(
            'giscedata_tarifas_peajes_20220101'
        )
        self.openerp.install_module(
            'giscedata_tarifas_cargos_20220101'
        )

        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user

            token = self.get_esios_token()

            contract_obj = self.openerp.pool.get('giscedata.polissa')
            imd_obj = self.openerp.pool.get('ir.model.data')

            # gets contract 018 (with tariff 2.0TD)
            contract_id_index = imd_obj.get_object_reference(
                cursor, uid, 'giscedata_polissa', 'polissa_tarifa_018'
            )[1]

            pricelist_id = imd_obj.get_object_reference(
                cursor, uid, 'giscedata_facturacio',
                'pricelist_tarifas_electricidad'
            )[1]

            formula_name = self.set_indexed_formula(
                cursor, uid, pricelist_id, 'indexed_formula_balears_som'
            )

            contract_obj.write(cursor, uid, [contract_id_index], {'mode_facturacio': 'index'})

            contract_obj.send_signal(
                cursor, uid, [contract_id_index], ['validar', 'contracte']
            )
            self.crear_modcon(
                cursor, uid, contract_id_index, '2022-01-01', '2022-12-31'
            )

            context = {'llista_preu': pricelist_id}
            versions = facturador_obj.versions_de_preus(
                cursor, uid, contract_id_index, '2022-01-01', '2022-12-31',
                context
            )

            curve_data = self.get_curve()
            curve = Curve(datetime(2022, 1, 1))
            curve.load(curve_data)

            consums = {
                'activa': {'2022-01-01': curve_data},
                'reactiva': {'P1': 2}
            }
            tarifa = Tarifa20TDPoolSOM(
                consums, {},
                '2022-01-01', '2022-01-31',
                facturacio=1, facturacio_potencia='icp',
                data_inici_periode='2022-01-01',
                data_final_periode='2022-01-31',
                potencies_contractades={'P1': 4.6, 'P2': 4.6},
                versions=versions,
                holidays=HOLIDAYS,
                esios_token=token,
                audit=['pmd', 'curve', 'ph', 'phf'],
                indexed_formula=formula_name,
                geom_zone='2'
            )

            tarifa.phf_calc_balears(curve, date(2022, 1, 1))

            # test component
            tarifa.factura_energia()
            assert tarifa.code == '2.0TD'

            self.assert_curve_audit(tarifa, curve)
            self.assert_audit_csv_row(
                tarifa, 'ph', ['2022-01-01 01', '1.187037', '20220101000000', '']
            )
            self.assert_audit_csv_row(
                tarifa, 'phf', ['2022-01-01 01', '0.001187', '20220101000000', '']
            )

    def test_phf_canaries(self):
        facturador_obj = self.openerp.pool.get(
            'giscedata.facturacio.facturador'
        )
        self.openerp.install_module(
            'giscedata_tarifas_pagos_capacidad_20220101'
        )
        self.openerp.install_module(
            'giscedata_tarifas_peajes_20220101'
        )
        self.openerp.install_module(
            'giscedata_tarifas_cargos_20220101'
        )

        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user

            token = self.get_esios_token()

            contract_obj = self.openerp.pool.get('giscedata.polissa')
            imd_obj = self.openerp.pool.get('ir.model.data')

            # gets contract 018 (with tariff 2.0TD)
            contract_id_index = imd_obj.get_object_reference(
                cursor, uid, 'giscedata_polissa', 'polissa_tarifa_018'
            )[1]

            pricelist_id = imd_obj.get_object_reference(
                cursor, uid, 'giscedata_facturacio',
                'pricelist_tarifas_electricidad'
            )[1]

            formula_name = self.set_indexed_formula(
                cursor, uid, pricelist_id, 'indexed_formula_canaries_som'
            )

            contract_obj.write(cursor, uid, [contract_id_index], {'mode_facturacio': 'index'})

            contract_obj.send_signal(
                cursor, uid, [contract_id_index], ['validar', 'contracte']
            )
            self.crear_modcon(
                cursor, uid, contract_id_index, '2022-01-01', '2022-12-31'
            )

            context = {'llista_preu': pricelist_id}
            versions = facturador_obj.versions_de_preus(
                cursor, uid, contract_id_index, '2022-01-01', '2022-12-31',
                context
            )

            curve_data = self.get_curve()
            curve = Curve(datetime(2022, 1, 1))
            curve.load(curve_data)

            consums = {
                'activa': {'2022-01-01': curve_data},
                'reactiva': {'P1': 2}
            }
            tarifa = Tarifa20TDPoolSOM(
                consums, {},
                '2022-01-01', '2022-01-31',
                facturacio=1, facturacio_potencia='icp',
                data_inici_periode='2022-01-01',
                data_final_periode='2022-01-31',
                potencies_contractades={'P1': 4.6, 'P2': 4.6},
                versions=versions,
                holidays=HOLIDAYS,
                esios_token=token,
                audit=['pmd', 'curve', 'ph', 'phf'],
                indexed_formula=formula_name,
                geom_zone='3'
            )

            tarifa.phf_calc_canaries(curve, date(2022, 1, 1))

            # test component
            tarifa.factura_energia()
            assert tarifa.code == '2.0TD'

            self.assert_curve_audit(tarifa, curve)
            self.assert_audit_csv_row(
                tarifa, 'ph', ['2022-01-01 01', '1.176631', '20220101000000', '']
            )
            self.assert_audit_csv_row(
                tarifa, 'phf', ['2022-01-01 01', '0.001177', '20220101000000', '']
            )

    def test_phf_peninsula_reganecu_qh(self):
        token = self.get_esios_token()

        facturador_obj = self.openerp.pool.get(
            'giscedata.facturacio.facturador'
        )
        self.openerp.install_module(
            'giscedata_tarifas_pagos_capacidad_20170101'
        )
        self.openerp.install_module(
            'giscedata_tarifas_peajes_20170101'
        )
        with Transaction().start(self.database) as txn:
            cursor = txn.cursor
            uid = txn.user

            wiz_obj = self.openerp.pool.get('wizard.giscedata.import.reganecu')
            txt_path = get_module_resource(
                'giscedata_facturacio_indexada_som', 'tests', 'fixtures',
                'C3_reganecuQH_20170101_18XSOMEN-12345-U'
            )
            with open(txt_path, 'rb') as f:
                txt_file = f.read()
            wiz_create_vals = {
                'file': base64.b64encode(txt_file),
                'filename': 'C3_reganecuQH_20170101_18XSOMEN-12345-U.txt'
            }
            wiz_id = wiz_obj.create(cursor, uid, wiz_create_vals, context={})
            wiz_obj.load(cursor, uid, [wiz_id], context={})

            contract_obj = self.openerp.pool.get('giscedata.polissa')
            imd_obj = self.openerp.pool.get('ir.model.data')

            # gets contract 0001
            contract_id_index = self.get_contract_id(cursor, uid)

            pricelist_id = imd_obj.get_object_reference(
                cursor, uid, 'giscedata_facturacio',
                'pricelist_tarifas_electricidad'
            )[1]

            formula_name = self.set_indexed_formula(
                cursor, uid, pricelist_id, 'indexed_formula_peninsula_som'
            )

            contract_obj.send_signal(
                cursor, uid, [contract_id_index], ['validar', 'contracte']
            )
            self.crear_modcon(
                cursor, uid, contract_id_index, '2017-01-01', '2017-12-31'
            )

            context = {'llista_preu': pricelist_id}
            versions = facturador_obj.versions_de_preus(
                cursor, uid, contract_id_index, '2017-01-01', '2017-01-31',
                context
            )

            curve_data = self.get_curve()
            curve = Curve(datetime(2017, 1, 1))
            curve.load(curve_data)

            consums = {
                'activa': {'2017-01-01': curve_data},
                'reactiva': {'P1': 2}
            }
            tarifa = Tarifa20APoolSOM(
                consums, {},
                '2017-01-01', '2017-01-31',
                facturacio=1, facturacio_potencia='icp',
                data_inici_periode='2017-01-01',
                data_final_periode='2017-01-31',
                potencies_contractades={'P1': 4.6},
                versions=versions,
                holidays=HOLIDAYS,
                esios_token=token,
                audit=['pmd', 'curve'],
                indexed_formula=formula_name
            )

            getattr(tarifa, tarifa.phf_function)(
                curve, date(2017, 1, 1)
            )

            # test component
            tarifa.factura_energia()
            assert tarifa.code == '2.0A'

            self.assert_curve_audit(tarifa, curve)
