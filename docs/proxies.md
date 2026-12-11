# todosmith behind another proxy

The [README](../README.md#https)'s `compose.https.yaml` gives todosmith a Caddy of its own, on todosmith's port. This page is for when there's a proxy already, or should be one for several services.

## One Caddy shared with other services

If the server also runs other web services, one Caddy in front of all of them is tidier: one place for certificates and the DNS token, and addresses without a port (`https://todo.example.com`). The same goes if you already run Caddy. That Caddy lives in its own folder, outside todosmith's, and reaches todosmith over a Docker network both join. (One Caddy in front of todosmith and other services was tried all in one compose file, with Caddy's own certificate authority; the separate folder below is the same idea, untried as written.)

```bash
docker network create proxy
```

In todosmith's folder, leave `compose.https.yaml` out and add a `compose.override.yaml`:

```yaml
services:
  todosmith:
    ports: !reset []                      # only Caddy reaches it
    networks: [default, proxy]
    environment:
      TODOSMITH_PUBLIC_URL: https://todo.example.com
      TODOSMITH_TRUSTED_PROXIES: "*"      # believe Caddy's X-Forwarded-* headers
networks:
  proxy:
    external: true
```

And in Caddy's own folder, a `compose.yaml` that joins the same network and publishes ports 443 (and 80, for redirects), and a `Caddyfile` with a site for todosmith next to those of your other services:

```
todo.example.com {
	tls {
		dns cloudflare {env.CLOUDFLARE_API_TOKEN}
	}
	reverse_proxy todosmith:8769
}
```

For the DNS provider's add-on, todosmith's [`caddy/Dockerfile`](../caddy/Dockerfile) builds the official image with it, without todosmith's own settings check (`docker build --target base-with-dns --build-arg CADDY_DNS=cloudflare -t caddy-cloudflare caddy`), or see [Caddy's instructions](https://caddyserver.com/docs/build). For Caddy's own certificate authority instead, write `tls internal` and [trust its root certificate](../README.md#https) on each device.

## Your own proxy

Any other proxy works too (nginx, Traefik, `tailscale serve`), if it passes on the `Host` the browser sent and says HTTPS with `X-Forwarded-Proto` (nginx needs `proxy_set_header` lines for both), passes everything at the root of one address, and doesn't buffer the live updates (`/api/events`). Set `TODOSMITH_PUBLIC_URL` to the address you type into the browser and, if the proxy isn't on the same machine, `TODOSMITH_TRUSTED_PROXIES` to its address; keep todosmith's own port reachable only by the proxy. nginx and Traefik were tried this way; `tailscale serve` wasn't.

If the proxy sends its own name for the server instead of the browser's, todosmith answers `421` with a hint ([names](interfaces.md#names)).
