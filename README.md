# django-template-streaming

[![Tests](https://github.com/ArchiveBox/django-template-streaming/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-template-streaming/actions/workflows/tests.yml)
![Django 5.2+](https://img.shields.io/badge/Django-5.2%2B-0C4B33?logo=django&logoColor=white)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-306998?logo=python&logoColor=white)

🌊 Send the start of a Django page while a template tag renders the rest. Under ASGI, the heading, permission rows and closing tag arrive in three chunks. Here curl shows the size of each chunk in hexadecimal.

![Raw HTTP chunks from a Django permissions list](docs/images/chunks.png)

```sh
uv add git+https://github.com/ArchiveBox/django-template-streaming.git
```

```mermaid
flowchart LR
    A["TemplateResponse"] --> B["Opening HTML"] --> C["Deferred block"] --> D["Closing HTML"]
```

Opt in a trusted `TemplateResponse` from your middleware. Choose a block that can finish after headers and cookies have been sent.

```python
from django_template_streaming import UIGZipMiddleware, stream_ui_response


class PermissionsMiddleware(UIGZipMiddleware):
    def process_template_response(self, request, response):
        if response.template_name == "permissions.html":
            stream_ui_response(request, response, defer_key="defer_rows")
        return response
```

Add the dotted path of `PermissionsMiddleware` to `MIDDLEWARE`. It applies gzip to eligible responses across the site. To limit compression to specific routes, call `super().process_response(request, response)` only for those routes.

In your template tag, pass a callable that returns the block’s HTML. Use `{% permission_rows %}` once inside the list.

```python
from django import template
from django.template.loader import render_to_string

register = template.Library()


@register.simple_tag(takes_context=True)
def permission_rows(context):
    def render_rows():
        return render_to_string("rows.html", {"permissions": context["permissions"]})

    defer = context.get("defer_rows")
    return defer(render_rows) if defer else render_rows()
```

With gzip enabled, each chunk is compressed and flushed off the ASGI event loop. Curl displays the decoded response below.

![Gzip response with the complete permissions list](docs/images/gzip.png)

The [working example](tests/test_settings_stream.py) compares the streamed page with ordinary Django rendering under WSGI. Django also renders the full page when debug mode is on, the request includes a range, or a post-render callback needs the complete document.
