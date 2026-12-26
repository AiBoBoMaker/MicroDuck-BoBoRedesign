import ipaddress
import threading
import unittest
from unittest.mock import patch

import lan_scan


class DuckDiscoveryTests(unittest.TestCase):
    def test_mask_and_advertised_names(self):
        rows = [('wifi', '10.0.21.80', '255.255.254.0')]
        with patch.object(lan_scan, '_interface_details', return_value=rows), patch.object(lan_scan.sys, 'platform', 'linux'):
            networks = lan_scan.local_networks()
        self.assertEqual(networks, [ipaddress.ip_network('10.0.20.0/23')])
        answers = [(None, None, None, None, (ip, 0))
                   for ip in ('10.0.20.12', '10.0.21.80', '10.0.22.12')]
        with patch.object(lan_scan.socket, 'getaddrinfo', return_value=answers):
            ducks = list(lan_scan.advertised_ducks(networks, {'10.0.21.80'}, threading.Event()))
        self.assertEqual([d['ip'] for d in ducks], ['10.0.20.12'])
        self.assertIsNone(ducks[0]['ssh_open'])
