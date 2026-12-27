import {readFileSync, appendFileSync} from 'node:fs';
const files = ['AUTHORS', 'LICENSE.txt', 'docs/LICENSE.MPL-2.0', 'docs/LICENSE.BSD-2-Clause', 'docs/LICENSE.BSD-3-Clause', 'vendor/pako/LICENSE'];
const notice = files.map(file => readFileSync('node_modules/@novnc/novnc/'+file,'utf8')).join('\n');
appendFileSync('dist/portal.js','\n/* noVNC 1.7.0 source: https://registry.npmjs.org/@novnc/novnc/-/novnc-1.7.0.tgz\n'+notice.replaceAll('*/','* /')+'\n*/\n');
