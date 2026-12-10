### Security
- `workcenter stock` follows a redirect only to the same scheme and host: urllib followed one to any host with every header the request carried (LCSC's key, DigiKey's bearer token) and took that host's body as the source's answer. A redirect elsewhere is `bad answer`, which names the host and never the address.
