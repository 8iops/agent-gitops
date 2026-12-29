// Only labels returned by the authenticated operator endpoint may be selected.
export function profileMenu(labels, previous) {
  const accounts = new Map();
  for (const label of labels) {
    const [platform, account] = label.split(':');
    if (!accounts.has(account)) accounts.set(account, []);
    accounts.get(account).push(platform);
  }
  const shared = labels.includes('meta:a') && labels.some(label => label.endsWith(':legacy-a'));
  const initial = labels.includes(previous) ? previous :
    labels.includes('meta:a') ? 'meta:a' : labels[0];
  return {accounts, initial, shared};
}

export function sharedTarget(menu, platform, account) {
  return menu.shared && account === 'a' &&
    (platform === 'meta' || menu.accounts.get('legacy-a').includes(platform));
}

export function switchInPlace(menu, current, next) {
  return current !== next && [current, next].every(label =>
    sharedTarget(menu, ...label.split(':')));
}
