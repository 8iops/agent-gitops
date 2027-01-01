// The home page shows the same 3D comb as Hive, with the public state of each agent.
const box = document.querySelector('.comb');
const zh = document.documentElement.lang === 'zh-CN', home = zh ? '/zh-CN/centurion/' : '/centurion/';
const bare = src => 'data:image/svg+xml;base64,' + btoa(atob(src.split(',')[1]).replace(/<rect width="200" height="200" fill="url\(#sky\)"\/><circle cx="100" cy="100" r="94"[^>]*\/>/, ''));
const read = async url => {
  const response = await fetch(url, {credentials: 'omit', signal: AbortSignal.timeout(10000)});
  if (!response.ok) throw Error(response.status);
  return response.json();
};

async function show() {
  const portraits = await read('/hive/portraits.json');
  // A failed read says nothing about an agent, so its cell then stays gray.
  const known = new Map((await read('https://eighti.service.re8ch.com/public/agents').catch(() => ({agents: []}))).agents.map(a => [a.agentRef, a.available]));
  const cells = [...box.querySelectorAll('a')].map(a => {
    const name = a.textContent, ref = 'centurion-' + name.toLowerCase(), on = known.get(ref) === true;
    return {ref, name, face: bare(portraits[name]), state: on ? 'on' : '', stateLabel: on ? (zh ? '可用' : 'Available') : (zh ? '状态未知' : 'Status unknown'), memory: 0, pass: true, active: false};
  });
  const {mount} = await import('/hive/comb.js');
  mount(box, ref => { location.href = home + ref.replace('centurion-', '') + '/'; }).update([{label: 'Centurion', cells}]);
}
// Without WebGL or the data, the plain list of links stays.
const list = [...box.childNodes];
box.classList.add('loading');
show().catch(() => box.replaceChildren(...list)).finally(() => box.classList.remove('loading'));
