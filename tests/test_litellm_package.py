import unittest

from operations.modules.litellm import render


class GatewayPackage(unittest.TestCase):
    def setUp(self):
        self.selection = dict(schemaVersion=1, customerId="alpha", installationId="pilot",
                              components=[dict(component="litellm", mode="managed")])

    def package(self):
        return render(self.selection, "pilot", "model-a")

    def test_shared_installation_name_does_not_share_authority(self):
        first = self.package()
        self.selection["customerId"] = "beta"
        second = self.package()
        self.assertNotEqual(first["requiredBinding"], second["requiredBinding"])
        for package in (first, second):
            self.assertFalse(package["executionAllowed"])
            resources = {item["kind"]: item for item in package["inventory"]}
            self.assertEqual(set(resources), {"Service", "ConfigMap", "Deployment", "NetworkPolicy"})
            pod = resources["Deployment"]["spec"]["template"]
            self.assertFalse(pod["spec"]["automountServiceAccountToken"])
            self.assertEqual(resources["Service"]["spec"]["selector"], pod["metadata"]["labels"])
            self.assertEqual(resources["NetworkPolicy"]["spec"]["podSelector"]["matchLabels"],
                             pod["metadata"]["labels"])
            for var in pod["spec"]["containers"][0]["env"]:
                self.assertEqual(var["valueFrom"]["secretKeyRef"]["name"], package["requiredBinding"])

    def test_refuse_unselected_or_injected_provider(self):
        with self.assertRaises(ValueError):
            render(self.selection, "pilot", "other/model")
        self.selection["components"][0]["mode"] = "disabled"
        with self.assertRaises(ValueError):
            self.package()
