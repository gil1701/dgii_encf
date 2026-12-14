import unittest

from dgii_encf.dgii_encf.doctype.ecf_settings.dgii_endpoints import (
    apply_official_dgii_endpoints,
    clear_stale_dgii_endpoints,
    official_dgii_endpoints,
)


class DGIIEndpointTests(unittest.TestCase):
    def test_builds_official_testecf_service_urls(self):
        self.assertEqual(
            official_dgii_endpoints("TesteCF"),
            {
                "seed_url": "https://ecf.dgii.gov.do/TesteCF/Autenticacion/api/Autenticacion/Semilla",
                "validate_seed_url": "https://ecf.dgii.gov.do/TesteCF/Autenticacion/api/Autenticacion/ValidarSemilla",
                "receive_ecf_url": "https://ecf.dgii.gov.do/TesteCF/Recepcion/api/FacturasElectronicas",
                "receive_rfce_url": "https://fc.dgii.gov.do/testecf/recepcionfc/api/recepcion/ecf",
                "cancel_ecf_url": "https://ecf.dgii.gov.do/testecf/anulacionrangos/api/Operaciones/AnularRango",
                "status_url": "https://ecf.dgii.gov.do/TesteCF/ConsultaResultado/api/Consultas/Estado",
                "ecf_status_url": "https://ecf.dgii.gov.do/TesteCF/ConsultaEstado/api/consultas/estado",
                "track_ids_url": "https://ecf.dgii.gov.do/testecf/consultatrackids/api/TrackIds/Consulta",
                "commercial_approval_url": "https://ecf.dgii.gov.do/TesteCF/AprobacionComercial/api/aprobacioncomercial",
            },
        )

    def test_supports_other_documented_dgii_environments(self):
        endpoints = official_dgii_endpoints("CerteCF")
        production_endpoints = official_dgii_endpoints("eCF")

        self.assertTrue(
            all(
                "/CerteCF/" in value
                for key, value in endpoints.items()
                if key not in {"receive_rfce_url", "cancel_ecf_url", "ecf_status_url"}
            )
        )
        self.assertNotIn("ecf_status_url", endpoints)
        self.assertIn("ecf_status_url", official_dgii_endpoints("TesteCF"))
        self.assertIn("ecf_status_url", production_endpoints)
        self.assertEqual(
            endpoints["receive_rfce_url"],
            "https://fc.dgii.gov.do/Certecf/recepcionfc/api/recepcion/ecf",
        )
        self.assertNotIn("cancel_ecf_url", endpoints)
        self.assertEqual(
            production_endpoints["cancel_ecf_url"],
            "https://ecf.dgii.gov.do/eCF/anulacionrangos/api/Operaciones/AnularRango",
        )
        self.assertNotIn("track_ids_url", endpoints)
        self.assertEqual(
            production_endpoints["track_ids_url"],
            "https://ecf.dgii.gov.do/ecf/consultatrackids/api/TrackIds/Consulta",
        )

    def test_applies_official_rfce_endpoint_to_settings(self):
        class FakeSettings:
            def __init__(self):
                self.values = {
                    "receive_rfce_url": "manually-configured",
                    "ecf_status_url": "https://ecf.dgii.gov.do/CerteCF/ConsultaEstado/api/consultas/estado",
                }

            def set(self, fieldname, value):
                self.values[fieldname] = value

            def get(self, fieldname):
                return self.values.get(fieldname)

        settings = FakeSettings()
        configured = apply_official_dgii_endpoints(settings, "TesteCF")

        self.assertEqual(settings.values["seed_url"], configured["seed_url"])
        self.assertEqual(settings.values["receive_rfce_url"], configured["receive_rfce_url"])
        self.assertEqual(
            settings.values["receive_rfce_url"],
            "https://fc.dgii.gov.do/testecf/recepcionfc/api/recepcion/ecf",
        )

    def test_removes_the_previously_generated_certecf_status_endpoint(self):
        class FakeSettings:
            def __init__(self):
                self.values = {
                    "ecf_status_url": "https://ecf.dgii.gov.do/CerteCF/ConsultaEstado/api/consultas/estado/"
                }

            def get(self, fieldname):
                return self.values.get(fieldname)

            def set(self, fieldname, value):
                self.values[fieldname] = value

        settings = FakeSettings()

        apply_official_dgii_endpoints(settings, "CerteCF")

        self.assertIsNone(settings.values["ecf_status_url"])

    def test_preserves_an_explicit_certecf_status_endpoint(self):
        class FakeSettings:
            def __init__(self):
                self.values = {"ecf_status_url": "https://dgii.example/authorized-status"}

            def get(self, fieldname):
                return self.values.get(fieldname)

            def set(self, fieldname, value):
                self.values[fieldname] = value

        settings = FakeSettings()

        apply_official_dgii_endpoints(settings, "CerteCF")

        self.assertEqual(settings.values["ecf_status_url"], "https://dgii.example/authorized-status")

    def test_clears_only_endpoint_values_inherited_from_the_previous_environment(self):
        class FakeSettings:
            def __init__(self, environment, values):
                self.environment = environment
                self.values = values

            def get(self, fieldname):
                return self.values.get(fieldname)

            def set(self, fieldname, value):
                self.values[fieldname] = value

        previous = FakeSettings(
            "TesteCF",
            {
                "seed_url": "https://test/seed",
                "receive_rfce_url": "https://test/rfce",
                "track_ids_url": "https://test/track-ids",
            },
        )
        current = FakeSettings(
            "Local/Personalizado",
            {
                "seed_url": "https://test/seed",
                "receive_rfce_url": "http://dgii-mock/rfce",
                "track_ids_url": "https://test/track-ids",
            },
        )

        clear_stale_dgii_endpoints(current, previous)

        self.assertIsNone(current.values["seed_url"])
        self.assertEqual(current.values["receive_rfce_url"], "http://dgii-mock/rfce")
        self.assertIsNone(current.values["track_ids_url"])

    def test_does_not_invent_urls_for_local_or_unknown_environments(self):
        for environment in ("Local/Personalizado", "unknown"):
            with self.subTest(environment=environment), self.assertRaises(ValueError):
                official_dgii_endpoints(environment)


if __name__ == "__main__":
    unittest.main()