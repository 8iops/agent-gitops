import copy
import unittest
from activation import LOCK, render

class ActivationTests(unittest.TestCase):
    def setUp(self):
        self.snapshot={'metadata':{'namespace':'cube-trial','name':'cube-recovery-node-test','uid':'uid','resourceVersion':'42'},'hostNetwork':False,'controller':{'kind':'DaemonSet','name':'cube-recovery-node','uid':'dsuid','index':0},'cubelet':{'containerID':'containerd://same','restartCount':0,'index':0},'containers':[{'name':'cubelet','image':'unchanged'},{'name':'network-agent','image':LOCK['previousNetworkAgent']}],'ephemeralContainersFieldPresent':False,'ephemeralContainerNames':[],'networkCIDR':'172.16.0.0/18','gateway':'172.16.0.1'}
    def test_network_only_image_with_uid_rv_and_index_guards(self):
        patch=render(self.snapshot,'network')
        self.assertEqual([p['path'] for p in patch[:2]],['/metadata/uid','/metadata/resourceVersion'])
        self.assertEqual(patch[-1],{'op':'replace','path':'/spec/containers/1/image','value':LOCK['networkAgent']})
        self.assertEqual(len([p for p in patch if p['op']!='test']),1)
    def test_ephemeral_no_secret_volume_or_guest_mutation(self):
        for stage in ('proxy','net'):
            p=render(self.snapshot,stage);c=p[-1]['value']
            self.assertEqual(p[-1]['path'],'/spec/ephemeralContainers/-')
            self.assertFalse(c['securityContext']['privileged'])
            self.assertNotIn('SYS_ADMIN',c['securityContext']['capabilities']['add'])
            self.assertNotIn('volumeMounts',c);self.assertNotIn('ports',c);self.assertNotIn('targetContainerName',c)
            for env in c.get('env',[]):self.assertNotIn('valueFrom',env)
            self.snapshot['ephemeralContainerNames']=[c['name']]
            with self.assertRaises(ValueError):render(self.snapshot,stage)
            self.snapshot['ephemeralContainerNames']=[]
    def test_wrong_target_unknown_image_and_gateway_refused(self):
        for mutation in ('namespace','uid','image','hostNetwork','gateway','owner','cubeletID'):
            s=copy.deepcopy(self.snapshot)
            if mutation=='namespace':s['metadata']['namespace']='default'
            if mutation=='uid':s['metadata']['uid']=''
            if mutation=='image':s['containers'][1]['image']='unreviewed'
            if mutation=='hostNetwork':s['hostNetwork']=True
            if mutation=='owner':s['controller']['uid']=''
            if mutation=='cubeletID':s['cubelet']['containerID']=''
            if mutation=='gateway':s['gateway']='10.0.0.1'
            with self.assertRaises(ValueError):render(s,'net' if mutation=='gateway' else 'network')

if __name__=='__main__':unittest.main()

class NativeCIDRTests(unittest.TestCase):
    def setUp(self):ActivationTests.setUp(self)
    def test_native_variable_matches_validated_cidr_for_all_private_ranges(self):
        for cidr,gateway in [('172.16.0.0/24','172.16.0.1'),('10.42.0.0/16','10.42.0.1'),('192.168.8.0/24','192.168.8.1')]:
            self.snapshot.update(networkCIDR=cidr,gateway=gateway)
            env={e['name']:e['value'] for e in render(self.snapshot,'net')[-1]['value']['env']}
            self.assertEqual(env['CUBE_SANDBOX_NETWORK_CIDR'],cidr)
            self.assertNotIn('CUBE_TPROXY_ON_IP',env)
    def test_existing_helper_repair_uses_native_script_not_custom_rules(self):
        from repair_net import repair
        self.snapshot['ephemeralContainerNames']=['restricted-egress-net-d2167f9']
        command=repair(self.snapshot)['command'][-1]
        self.assertIn('export CUBE_SANDBOX_NETWORK_CIDR=172.16.0.0/18',command)
        self.assertIn('"$script" up',command)
        self.assertNotIn('iptables ',command)
        self.assertNotIn('kill ',command)
        self.snapshot['gateway']='10.1.1.1'
        with self.assertRaises(ValueError):repair(self.snapshot)

class NativeRouteRepairTests(unittest.TestCase):
    def setUp(self):ActivationTests.setUp(self)
    def test_native_route_repair_is_hash_guarded_and_native_only(self):
        from repair_route import repair_route, FIXED_LINE
        self.snapshot['ephemeralContainerNames']=['restricted-egress-net-d2167f9']
        operation=repair_route(self.snapshot);command=operation['command'][-1]
        self.assertIn(LOCK['nativeNetScriptSHA256'],command)
        self.assertIn(LOCK['nativeNetRouteFixedSHA256'],command)
        self.assertIn('default|0\\.0\\.0\\.0/0',FIXED_LINE)
        self.assertIn('mv "$temporary" "$native"',command)
        self.assertNotIn('iptables ',command)
        self.assertNotIn('route add ',command)
        self.assertNotIn('kill ',command)
