# OpenBao's server settings. No secrets in here: the repo is public.
ui = true

storage "raft" {
  path    = "/openbao/data"
  node_id = "pi"
}

# Plain HTTP inside Docker; Traefik adds HTTPS.
listener "tcp" {
  address         = "0.0.0.0:8200"
  cluster_address = "127.0.0.1:8201"
  tls_disable     = true
}

# Unseals by itself at start. To change the key: move these two values to
# previous_key_id and previous_key, and give the new file a new id.
seal "static" {
  current_key_id = "pi-1"
  current_key    = "file:///run/secrets/unseal_key"
}

api_addr     = "http://openbao:8200"
cluster_addr = "http://127.0.0.1:8201"
