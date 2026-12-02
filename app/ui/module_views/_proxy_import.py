from app.core.models import ProxyConfig
from app.i18n import tr
from app.storage.parsers import parse_proxies
from app.ui.widgets.drop_zone import DropZone


def load_proxy_file(path: str, drop_zone: DropZone) -> list[ProxyConfig]:
    try:
        proxies, rejected = parse_proxies(path)
    except OSError as e:
        drop_zone.set_status(tr("error_fmt").format(e=e.strerror))
        return []
    except UnicodeError:
        drop_zone.set_status(tr("proxy_file_encoding_error"))
        return []

    if rejected:
        status = tr("proxy_import_with_rejections").format(n=len(proxies), rejected=rejected)
    else:
        status = tr("n_proxies_loaded").format(n=len(proxies))
    drop_zone.set_status(status)
    return proxies
