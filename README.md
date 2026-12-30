# django-template-streaming

[![Tests](https://github.com/ArchiveBox/django-template-streaming/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-template-streaming/actions/workflows/tests.yml)
![Django 5.2+](https://img.shields.io/badge/Django-5.2%2B-0C4B33?logo=django&logoColor=white)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-306998?logo=python&logoColor=white)

🌊 An administrator opens a permissions page. The heading and navigation are ready, but Django is still waiting for the database to return the rows. Normally Django finishes the entire HTML page before sending it to the browser. That works well for fast pages. When one list is slow, this library lets the browser start displaying the rest of the page while Django builds that list.

Here `curl`, a command-line HTTP client, shows the actual response in three pieces. The numbers `1e`, `68` and `6` are their sizes in hexadecimal. The first piece contains the heading, the second holds four user permissions and the third closes the list.

![Raw HTTP chunks from a Django permissions list](docs/images/chunks.png)

```sh
uv add git+https://github.com/ArchiveBox/django-template-streaming.git
```

```mermaid
flowchart LR
    A["TemplateResponse"] --> B["Opening HTML"] --> C["Permission rows"] --> D["Closing HTML"]
```

Run Django with an ASGI server such as Uvicorn, which can send a response in stages. With `DEBUG = False`, start from a view that returns a `TemplateResponse`. This lets Django wait to turn your template into HTML until it has applied the page’s settings.

```python
from django.contrib.auth.models import Permission
from django.template.response import TemplateResponse


def permissions(request):
    rows = Permission.objects.filter(content_type__app_label="auth", content_type__model="user").order_by("codename")
    return TemplateResponse(request, "permissions.html", {"permissions": rows})
```

Middleware is code that runs between your view and the browser. Put this class in your app’s `middleware.py` and add its full Python path to `MIDDLEWARE` in `settings.py`. It enables streaming for this template and gzip compression for eligible responses across the site.

```python
from django_template_streaming import UIGZipMiddleware, stream_ui_response


class PermissionsMiddleware(UIGZipMiddleware):
    def process_template_response(self, request, response):
        if response.template_name == "permissions.html":
            stream_ui_response(request, response, defer_key="defer_rows")
        return response
```

A template tag calls Python from HTML. Save this one as `templatetags/permissions.py` inside an installed app, beside an empty `templatetags/__init__.py`. It gives Django a function to run after sending the heading, so the list must be able to finish after headers and cookies have gone out.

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

Use [rows.html](tests/templates/rows.html) for the list items and call the tag once in `templates/permissions.html`.

```html
{% load permissions %}
<h1>User permissions</h1>
<ul>{% permission_rows %}</ul>
```

With gzip enabled, the server compresses each piece before sending it. Here `curl --compressed` decodes all four rows.

![The compressed response contains the same four permissions](docs/images/gzip.png)

Some pages need the whole document up front. The [working example](tests/test_settings_stream.py) calculates an `ETag`, a value browsers can use to check whether a page changed. Django finishes the HTML first and sends its total size in `Content-Length`. Debug mode, range requests and Django’s synchronous WSGI server also use ordinary rendering.

![The complete permissions page has an ETag and a length of 140 bytes](docs/images/buffered.png)

See Django’s [TemplateResponse guide](https://docs.djangoproject.com/en/5.2/ref/template-response/) and [ArchiveBox’s settings page](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/core/settings_stream.py) for how rendering fits into a request. To render one named block independently, see django-render-block ([PyPI](https://pypi.org/project/django-render-block/), [GitHub](https://github.com/clokep/django-render-block)).
