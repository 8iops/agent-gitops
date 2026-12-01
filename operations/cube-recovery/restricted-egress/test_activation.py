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
