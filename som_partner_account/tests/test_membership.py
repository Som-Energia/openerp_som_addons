# -*- coding: utf-8 -*-
from __future__ import absolute_import

from destral import testing
from destral.transaction import Transaction
from datetime import date
from osv import osv
from tools import convert_xml_import, file_open
from yamlns import namespace as ns
import mock


class TestAccountAccountSom(testing.OOTestCase):
    def model(self, model_name):
        return self.openerp.pool.get(model_name)

    def setUp(self):
        self.txn = Transaction().start(self.database)

        self.cursor = self.txn.cursor
        self.uid = self.txn.user

        self.adopter = self.get_ref("base", "main_partner")
        self.barbara = self.get_ref("base", "res_partner_c2c")
        self.cecilia = self.get_ref("base", "res_partner_agrolait")
        self.contract1_id = self.get_ref("giscedata_polissa", "polissa_0001")
        self.contract2_id = self.get_ref("giscedata_polissa", "polissa_0002")
        self.member_category = self.get_ref("som_partner_account", "res_partner_category_soci")
        self.partner_id = self.get_ref("base", "res_partner_c2c")

    def tearDown(self):
        self.txn.stop()

    def get_ref(self, module, ref):
        IrModel = self.openerp.pool.get("ir.model.data")
        return IrModel._get_obj(self.cursor, self.uid, module, ref).id

    def getCategories(self, partner_id):
        Partner = self.openerp.pool.get("res.partner")
        partner = Partner.read(
            self.cursor,
            self.uid,
            partner_id,
            [
                "category_id",
            ],
        )
        return partner["category_id"]

    def test_www_soci_uses_category_xml_id_instead_of_name(self):
        partner_obj = self.model("res.partner")
        category_obj = self.model("res.partner.category")
        # Simulate a rename that happened before the write protection was added.
        self.cursor.execute(
            "UPDATE res_partner_category SET name = %s WHERE id = %s",
            ("Categoria reanomenada", self.member_category),
        )
        other_category = category_obj.create(self.cursor, self.uid, {"name": "Soci"})
        partner_obj.write(self.cursor, self.uid, self.partner_id, {
            "ref": "S000123",
            "category_id": [(6, 0, [self.member_category])],
        })
        partner_obj.write(self.cursor, self.uid, self.cecilia, {
            "ref": "S000456",
            "category_id": [(6, 0, [other_category])],
        })

        partners = partner_obj.read(
            self.cursor, self.uid, [self.partner_id, self.cecilia], ["www_soci"]
        )
        self.assertEqual(
            {p["id"]: p["www_soci"] for p in partners},
            {self.partner_id: "123", self.cecilia: "---------"},
        )

    def test_member_category_cannot_be_edited(self):
        category_obj = self.model("res.partner.category")
        other_category = category_obj.create(self.cursor, self.uid, {"name": "Altra categoria"})

        with self.assertRaises(osv.except_osv) as error:
            category_obj.write(self.cursor, self.uid, self.member_category, {"active": False})
        self.assertEqual(error.exception.value, "No hauries d'editar aquesta categoria")
        with self.assertRaises(osv.except_osv):
            category_obj.write(
                self.cursor, self.uid, [other_category, self.member_category], {"name": "Nou nom"}
            )

        self.assertEqual(
            category_obj.read(self.cursor, self.uid, other_category, ["name"])["name"],
            "Altra categoria",
        )
        category_obj.write(self.cursor, self.uid, other_category, {"name": "Nou nom"})
        self.assertEqual(
            category_obj.read(self.cursor, self.uid, other_category, ["name"])["name"], "Nou nom"
        )

    def test_updating_category_xml_does_not_call_protected_write(self):
        with file_open("som_partner_account/partner_data.xml") as xml_file:
            convert_xml_import(self.cursor, "som_partner_account", xml_file, mode="update")

        self.assertEqual(
            self.get_ref("som_partner_account", "res_partner_category_soci"), self.member_category
        )

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__addsCategory(
            self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")

        oldCategories = self.getCategories(self.partner_id)

        Partner.become_member(self.cursor, self.uid, self.partner_id)

        self.assertEqual(
            oldCategories + [self.member_category],
            self.getCategories(self.partner_id),
        )
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__doNotAddCategoryTwice(
            self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")

        oldCategories = self.getCategories(self.partner_id)
        Partner.write(
            self.cursor, self.uid, self.partner_id, {"category_id": [(4, self.member_category)]}
        )

        Partner.become_member(self.cursor, self.uid, self.partner_id)

        self.assertEqual(
            oldCategories + [self.member_category], self.getCategories(self.partner_id)
        )
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__withNoPreviousRef(
            self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")

        Partner.write(
            self.cursor,
            self.uid,
            self.partner_id,
            dict(
                ref="",  # No ref
            ),
        )

        Partner.become_member(self.cursor, self.uid, self.partner_id)

        partner = Partner.read(self.cursor, self.uid, self.partner_id, ["ref"])

        self.assertRegexpMatches(
            partner["ref"],
            "S[0-9]{6}",
        )
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__withPreviousMemberRef_renewsIt(
            self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")

        Partner.write(
            self.cursor,
            self.uid,
            self.partner_id,
            dict(
                ref="S666666",  # Valid member ref
            ),
        )

        Partner.become_member(self.cursor, self.uid, self.partner_id)

        partner = Partner.read(self.cursor, self.uid, self.partner_id, ["ref"])

        self.assertNotEqual(partner["ref"], "S666666")
        self.assertRegexpMatches(
            partner["ref"],
            "S[0-9]{6}",
        )
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__withForcedMemberRef_usesIt(
            self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")

        Partner.write(
            self.cursor,
            self.uid,
            self.partner_id,
            dict(
                ref="",  # No ref
            ),
        )

        Partner.become_member(
            self.cursor, self.uid, self.partner_id, context={"force_ref": "S666666"})

        partner = Partner.read(self.cursor, self.uid, self.partner_id, ["ref"])

        self.assertEqual(partner["ref"], "S666666")
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__withNonMemberRef_changesIt(
            self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")

        Partner.write(
            self.cursor,
            self.uid,
            self.partner_id,
            dict(
                ref="T666666",  # Valid non member ref
            ),
        )

        Partner.become_member(self.cursor, self.uid, self.partner_id)

        partner = Partner.read(self.cursor, self.uid, self.partner_id, ["ref"])

        self.assertRegexpMatches(
            partner["ref"],
            "S[0-9]{6}",
        )
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    from plantmeter.testutils import assertNsEqual

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__createsMember(
            self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")
        Member = self.openerp.pool.get("somenergia.soci")

        member_id = Partner.become_member(self.cursor, self.uid, self.partner_id)

        self.assertTrue(member_id)

        member = Member.read(
            self.cursor,
            self.uid,
            member_id,
            [
                "partner_id",
                "data_baixa_soci",
                "baixa",
            ],
        )

        member = ns(member)
        member.partner_id = member.partner_id[0]

        self.assertNsEqual(
            member,
            ns(
                data_baixa_soci=False,
                baixa=False,
                id=member_id,
                partner_id=self.partner_id,
            ),
        )
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__whenMemberExist_keeps(
            self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")
        Member = self.openerp.pool.get("somenergia.soci")

        old_member_id = Partner.become_member(self.cursor, self.uid, self.partner_id)

        member_id = Partner.become_member(self.cursor, self.uid, self.partner_id)

        self.assertEqual(old_member_id, member_id)

        member = Member.read(self.cursor, self.uid, member_id, ["comment"])
        self.assertEqual(member["comment"], "")
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__whenMemberDroppedOut(
            self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")
        Member = self.openerp.pool.get("somenergia.soci")

        old_member_id = Partner.become_member(self.cursor, self.uid, self.partner_id)
        Member.write(
            self.cursor,
            self.uid,
            old_member_id,
            dict(
                data_baixa_soci="2010-01-01",
                baixa=True,
                comment="",
            ),
        )

        member_id = Partner.become_member(self.cursor, self.uid, self.partner_id)

        self.assertEqual(old_member_id, member_id)
        member = Member.read(
            self.cursor,
            self.uid,
            member_id,
            [
                "data_baixa_soci",
                "baixa",
                "comment",
            ],
        )
        self.assertNsEqual(
            ns(member),
            u"""
            data_baixa_soci: false
            baixa: false
            id: {id}
            comment: "{today:%Y-%m-%d} Donat d'alta quan estava de baixa des de 2010-01-01"
            """.format(
                id=member_id,
                today=date.today(),
            ),
        )
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__whenMemberDroppedOut_withPreviousComment_appends(
            self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")
        Member = self.openerp.pool.get("somenergia.soci")

        old_member_id = Partner.become_member(self.cursor, self.uid, self.partner_id)
        Member.write(
            self.cursor,
            self.uid,
            old_member_id,
            dict(
                data_baixa_soci="2010-01-01",
                baixa=True,
                comment="Previous comment",
            ),
        )

        member_id = Partner.become_member(self.cursor, self.uid, self.partner_id)

        member = Member.read(
            self.cursor,
            self.uid,
            member_id,
            [
                "comment",
            ],
        )
        self.assertEqual(
            member["comment"],
            "Previous comment\n"
            "{today:%Y-%m-%d} Donat d'alta quan estava de baixa des de 2010-01-01".format(
                today=date.today()
            ),
        )
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__whenCommentExists_doNotInsertNewLine(
            self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")
        Member = self.openerp.pool.get("somenergia.soci")

        old_member_id = Partner.become_member(self.cursor, self.uid, self.partner_id)
        Partner.write(self.cursor, self.uid, self.partner_id, dict(comment="Previous comment"))

        member_id = Partner.become_member(self.cursor, self.uid, self.partner_id)

        self.assertEqual(old_member_id, member_id)

        member = Member.read(self.cursor, self.uid, member_id, ["comment"])
        self.assertEqual(member["comment"], "Previous comment")
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__become_member__whenInactive(self, mock_subscribe, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")
        Member = self.openerp.pool.get("somenergia.soci")

        old_member_id = Partner.become_member(self.cursor, self.uid, self.partner_id)
        Member.write(
            self.cursor,
            self.uid,
            old_member_id,
            dict(
                active=False,
                data_baixa_soci="2010-01-01",
                baixa=True,
                comment="Previous comment",
            ),
        )

        member_id = Partner.become_member(self.cursor, self.uid, self.partner_id)

        self.assertEqual(member_id, old_member_id)

        member = Member.read(
            self.cursor,
            self.uid,
            member_id,
            [
                "active",
                "data_baixa_soci",
                "baixa",
                "comment",
            ],
        )

        self.assertNsEqual(
            ns(member),
            """\
            id: {id}
            active: True
            data_baixa_soci: False
            baixa: false
            comment: "Previous comment\\n{today:%Y-%m-%d} Donat d'alta quan estava de baixa des de 2010-01-01"  # noqa: E501
        """.format(
                id=member_id,
                today=date.today(),
            ),
        )
        mock_subscribe.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    def assertContractPeople(self, contract_id, member, owner, payer):
        Contract = self.openerp.pool.get("giscedata.polissa")

        contract = Contract.read(
            self.cursor,
            self.uid,
            contract_id,
            [
                "titular",
                "soci",
                "pagador",
            ],
        )
        contract["titular"] = contract["titular"] and contract["titular"][0]
        contract["pagador"] = contract["pagador"] and contract["pagador"][0]
        contract["soci"] = contract["soci"] and contract["soci"][0]

        self.assertNsEqual(
            ns(contract),
            u"""\
            id: {contract_id}
            titular: {owner}
            pagador: {payer}
            soci: {member}
        """.format(
                **locals()
            ),
        )

    def test__adopt_contracts_as_member__newMemberIsContractOwner(self):
        Partner = self.openerp.pool.get("res.partner")
        Contract = self.openerp.pool.get("giscedata.polissa")

        Contract.write(
            self.cursor,
            self.uid,
            self.contract1_id,
            dict(
                titular=self.adopter,
                pagador=self.barbara,
                soci=self.cecilia,
            ),
        )

        contract_ids = Partner.adopt_contracts_as_member(self.cursor, self.uid, self.adopter)

        self.assertEqual(contract_ids, [self.contract1_id])
        self.assertContractPeople(
            self.contract1_id,
            owner=self.adopter,
            payer=self.barbara,
            member=self.adopter,
        )

    def test__adopt_contracts_as_member__withNoContractsRelated(self):
        Partner = self.openerp.pool.get("res.partner")
        self.openerp.pool.get("giscedata.polissa")

        contract_ids = Partner.adopt_contracts_as_member(self.cursor, self.uid, self.adopter)

        self.assertEqual(contract_ids, [])

    def test__adopt_contracts_as_member__newMemberIsContractPayer(self):
        Partner = self.openerp.pool.get("res.partner")
        Contract = self.openerp.pool.get("giscedata.polissa")

        Contract.write(
            self.cursor,
            self.uid,
            self.contract1_id,
            dict(
                titular=self.barbara,
                pagador=self.adopter,
                soci=self.cecilia,
            ),
        )

        contract_ids = Partner.adopt_contracts_as_member(self.cursor, self.uid, self.adopter)

        self.assertEqual(contract_ids, [self.contract1_id])
        self.assertContractPeople(
            self.contract1_id,
            owner=self.barbara,
            payer=self.adopter,
            member=self.adopter,
        )

    def test__adopt_contracts_as_member__withManyContractsRelated(self):
        Partner = self.openerp.pool.get("res.partner")
        Contract = self.openerp.pool.get("giscedata.polissa")

        Contract.write(
            self.cursor,
            self.uid,
            self.contract1_id,
            dict(
                titular=self.barbara,
                pagador=self.adopter,
                soci=self.cecilia,
            ),
        )

        Contract.write(
            self.cursor,
            self.uid,
            self.contract2_id,
            dict(
                titular=self.adopter,
                pagador=self.barbara,
                soci=self.cecilia,
            ),
        )

        contract_ids = Partner.adopt_contracts_as_member(self.cursor, self.uid, self.adopter)

        self.assertEqual(contract_ids, [self.contract1_id, self.contract2_id])
        self.assertContractPeople(
            self.contract1_id,
            owner=self.barbara,
            payer=self.adopter,
            member=self.adopter,
        )
        self.assertContractPeople(
            self.contract2_id,
            owner=self.adopter,
            payer=self.barbara,
            member=self.adopter,
        )

    def test__adopt_contracts_as_member__payerIsMember_keepsIt(self):
        Partner = self.openerp.pool.get("res.partner")
        Contract = self.openerp.pool.get("giscedata.polissa")

        Contract.write(
            self.cursor,
            self.uid,
            self.contract1_id,
            dict(
                titular=self.adopter,
                pagador=self.barbara,
                soci=self.barbara,
            ),
        )

        contract_ids = Partner.adopt_contracts_as_member(self.cursor, self.uid, self.adopter)

        self.assertEqual(contract_ids, [])
        self.assertContractPeople(
            self.contract1_id,
            owner=self.adopter,
            payer=self.barbara,
            member=self.barbara,
        )

    def test__adopt_contracts_as_member__ownerIsMember_keepsIt(self):
        Partner = self.openerp.pool.get("res.partner")
        Contract = self.openerp.pool.get("giscedata.polissa")

        Contract.write(
            self.cursor,
            self.uid,
            self.contract1_id,
            dict(
                titular=self.barbara,
                pagador=self.adopter,
                soci=self.barbara,
            ),
        )

        contract_ids = Partner.adopt_contracts_as_member(self.cursor, self.uid, self.adopter)

        self.assertEqual(contract_ids, [])
        self.assertContractPeople(
            self.contract1_id,
            owner=self.barbara,
            payer=self.adopter,
            member=self.barbara,
        )

    def test__adopt_contracts_as_member__withNoPreviousMember_doesNotCrash(self):
        Partner = self.openerp.pool.get("res.partner")
        Contract = self.openerp.pool.get("giscedata.polissa")

        Contract.write(
            self.cursor,
            self.uid,
            self.contract1_id,
            dict(
                titular=self.barbara,
                pagador=self.adopter,
                soci=False,
            ),
        )

        contract_ids = Partner.adopt_contracts_as_member(self.cursor, self.uid, self.adopter)

        self.assertEqual(contract_ids, [self.contract1_id])
        self.assertContractPeople(
            self.contract1_id,
            owner=self.barbara,
            payer=self.adopter,
            member=self.adopter,
        )

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__button_assign_soci_seq__createsMember(
            self, mock_subscriu_socia_mailchimp_async, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")
        Member = self.openerp.pool.get("somenergia.soci")

        Partner.button_assign_soci_seq(self.cursor, self.uid, self.partner_id)

        member_id = Member.search(
            self.cursor,
            self.uid,
            [
                ("partner_id", "=", self.partner_id),
            ],
        )[0]

        self.assertTrue(member_id)

        member = Member.read(
            self.cursor,
            self.uid,
            member_id,
            [
                "partner_id",
                "data_baixa_soci",
                "baixa",
            ],
        )

        member = ns(member)
        member.partner_id = member.partner_id[0]

        self.assertNsEqual(
            member,
            ns(
                data_baixa_soci=False,
                baixa=False,
                id=member_id,
                partner_id=self.partner_id,
            ),
        )
        mock_subscriu_socia_mailchimp_async.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__button_assign_soci_seq__adoptsContract(
            self, mock_subscriu_socia_mailchimp_async, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")
        Contract = self.openerp.pool.get("giscedata.polissa")

        Contract.write(
            self.cursor,
            self.uid,
            self.contract1_id,
            dict(
                titular=self.adopter,
                pagador=self.cecilia,
                soci=self.barbara,
            ),
        )

        Partner.button_assign_soci_seq(self.cursor, self.uid, self.adopter)

        self.assertContractPeople(
            self.contract1_id,
            owner=self.adopter,
            payer=self.cecilia,
            member=self.adopter,
        )
        mock_subscriu_socia_mailchimp_async.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()

    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.subscribe_partner_in_members_lists")  # noqa: E501
    @mock.patch("som_polissa_soci.models.res_partner_address.ResPartnerAddress.unsubscribe_partner_in_customers_no_members_lists")  # noqa: E501
    def test__button_assign_soci_seq__withManyMembers(
            self, mock_subscriu_socia_mailchimp_async, mock_arxiva_client_mailchimp_async):
        Partner = self.openerp.pool.get("res.partner")
        Contract = self.openerp.pool.get("giscedata.polissa")

        Contract.write(
            self.cursor,
            self.uid,
            self.contract1_id,
            dict(
                titular=self.adopter,
                pagador=self.cecilia,
                soci=self.barbara,
            ),
        )

        Contract.write(
            self.cursor,
            self.uid,
            self.contract2_id,
            dict(
                titular=self.cecilia,
                pagador=self.cecilia,
                soci=self.barbara,
            ),
        )

        Partner.button_assign_soci_seq(
            self.cursor,
            self.uid,
            [
                self.adopter,
                self.cecilia,
            ],
        )

        self.assertContractPeople(
            self.contract1_id,
            owner=self.adopter,
            payer=self.cecilia,
            member=self.adopter,
        )
        self.assertContractPeople(
            self.contract2_id,
            owner=self.cecilia,
            payer=self.cecilia,
            member=self.cecilia,
        )
        mock_subscriu_socia_mailchimp_async.assert_called()
        mock_arxiva_client_mailchimp_async.assert_called()
