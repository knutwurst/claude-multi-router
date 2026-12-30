#!/bin/bash
set -euo pipefail
name="Claude Multi Router Local Signing"
keychain="$HOME/Library/Keychains/login.keychain-db"
if security find-certificate -c "$name" "$keychain" >/dev/null 2>&1; then
  echo "The certificate \"$name\" already exists."
  exit 0
fi
umask 077
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cat > "$work/cert.cnf" <<CNF
[req]
distinguished_name = dn
x509_extensions = v3
prompt = no
[dn]
CN = $name
[v3]
basicConstraints = critical,CA:false
keyUsage = critical,digitalSignature
extendedKeyUsage = critical,codeSigning
CNF
/usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -keyout "$work/key.pem" -out "$work/cert.pem" -config "$work/cert.cnf" 2>/dev/null
/usr/bin/openssl rand -hex 16 > "$work/pass"
/usr/bin/openssl pkcs12 -export -name "$name" -out "$work/cert.p12" -inkey "$work/key.pem" -in "$work/cert.pem" -passout "file:$work/pass"
security import "$work/cert.p12" -k "$keychain" -P "$(cat "$work/pass")" -T /usr/bin/codesign
echo "Created \"$name\". Run install.command again to sign the app with it."
