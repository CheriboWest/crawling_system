"""Production entrypoint: ``python -m app``.

Binds to API_HOST / PORT (Railway) or API_PORT, using the app's own logging.
"""

import uvicorn

from app.core.config import ConfigurationError, get_settings


def main() -> None:
    try:
        settings = get_settings()
    except ConfigurationError as exc:
        raise SystemExit(f"Startup aborted: {exc}") from None
    uvicorn.run(
        "app.main:app",
        host=settings.api_host,
        port=settings.api_port,
        log_config=None,  # logging is configured by the application
        proxy_headers=True,
        forwarded_allow_ips="*",  # Railway terminates TLS at its edge proxy
        access_log=False,  # request logging is done by middleware
    )


if __name__ == "__main__":
    main()
