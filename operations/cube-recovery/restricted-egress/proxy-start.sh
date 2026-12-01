set -euo pipefail
# The key is generated within this container and never enters the API or stdout.
umask 077
test "$(stat -f -c %T /dev/shm)" = tmpfs
mkdir -m 0700 /dev/shm/re8ch-egress-ca
rmdir /etc/cube/ca
ln -s /dev/shm/re8ch-egress-ca /etc/cube/ca
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
  -keyout /etc/cube/ca/cube-root-ca.key -out /etc/cube/ca/cube-root-ca.crt \
  -days 2 -subj '/CN=RE8CH bounded sandbox egress bootstrap' \
  -addext 'basicConstraints=critical,CA:TRUE' \
  -addext 'keyUsage=critical,keyCertSign,cRLSign' >/dev/null 2>&1
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes \
  -keyout /etc/cube/ca/placeholder.key -out /etc/cube/ca/placeholder.crt \
  -days 2 -subj '/CN=placeholder.invalid' >/dev/null 2>&1
chmod 0600 /etc/cube/ca/*.key
exec /usr/local/openresty/nginx/sbin/start.sh
