import unittest

from lxml import etree

from dgii_encf.dgii_encf.doctype.ecf_document.signing import sign_xml, verify_xml_signature
from tests.test_ecf_generation import make_test_certificate


DSIG_NAMESPACE = "http://www.w3.org/2000/09/xmldsig#"
SIGNATURE_TAG = f"{{{DSIG_NAMESPACE}}}Signature"


class ECFSignatureSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        p12, password = make_test_certificate()
        cls.signed_xml = sign_xml(b"<Root><Value>document</Value></Root>", p12, password)

    def _signed_root(self):
        return etree.fromstring(self.signed_xml)

    def test_accepts_one_direct_signature_for_the_complete_document(self):
        self.assertIsNotNone(verify_xml_signature(self.signed_xml))

    def test_rejects_an_extra_signature_nested_in_the_signed_signature_object(self):
        root = self._signed_root()
        signature = root.find(SIGNATURE_TAG)
        signature_object = etree.SubElement(signature, f"{{{DSIG_NAMESPACE}}}Object")
        etree.SubElement(signature_object, SIGNATURE_TAG)

        with self.assertRaisesRegex(ValueError, "exactamente una firma"):
            verify_xml_signature(etree.tostring(root))

    def test_rejects_signature_nested_below_a_wrapper_instead_of_root(self):
        root = etree.Element("Wrapper")
        root.append(self._signed_root())

        with self.assertRaisesRegex(ValueError, "hija directa"):
            verify_xml_signature(etree.tostring(root))

    def test_rejects_fragment_references_instead_of_the_complete_document(self):
        root = self._signed_root()
        reference = root.find(f"./{SIGNATURE_TAG}/{{{DSIG_NAMESPACE}}}SignedInfo/{{{DSIG_NAMESPACE}}}Reference")
        reference.set("URI", "#signed-part")

        with self.assertRaisesRegex(ValueError, "documento XML completo"):
            verify_xml_signature(etree.tostring(root))

    def test_rejects_additional_reference_transforms(self):
        root = self._signed_root()
        reference = root.find(f"./{SIGNATURE_TAG}/{{{DSIG_NAMESPACE}}}SignedInfo/{{{DSIG_NAMESPACE}}}Reference")
        etree.SubElement(reference.find(f"./{{{DSIG_NAMESPACE}}}Transforms"), f"{{{DSIG_NAMESPACE}}}Transform", Algorithm="http://www.w3.org/TR/1999/REC-xpath-19991116")

        with self.assertRaisesRegex(ValueError, "enveloped-signature y canonicalización inclusiva"):
            verify_xml_signature(etree.tostring(root))


if __name__ == "__main__":
    unittest.main()