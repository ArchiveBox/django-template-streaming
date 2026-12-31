# django-template-streaming

[![Tests](https://github.com/ArchiveBox/django-template-streaming/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-template-streaming/actions/workflows/tests.yml)
![Django 5.2+](https://img.shields.io/badge/Django-5.2%2B-0C4B33?logo=django&logoColor=white)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-306998?logo=python&logoColor=white)

🌊 **Show the start of a Django page while a slower section loads.** A reader can see a report heading and filters while Django retrieves the rows. The browser receives the entire page in one request.

- **Defer one section.** Keep the header, navigation and footer in the main template. Render the expensive part in a separate template with the same variables.
- **Delay the database query.** Pass a lazy queryset or a function that fetches the data when Django renders the section.
- **Keep forms working.** Cookies and headers travel with the opening HTML. Include the CSRF token in the main template for forms that submit changes.
- **Compress as you go.** Optional gzip middleware sends each compressed chunk as it becomes available.

![The heading, four Jane Austen titles and the closing HTML arrive separately](https://raw.githubusercontent.com/ArchiveBox/django-template-streaming/main/docs/images/chunks.png)

1. **Install**

   ```sh
   uv add git+https://github.com/ArchiveBox/django-template-streaming.git
   ```

2. **`views.py` · Defer one block of HTML**

   ```python
   from django.template.response import TemplateResponse
   from django_template_streaming import stream_ui_response
   from catalog.models import Book


   def books(request):
       rows = Book.objects.filter(author="Jane Austen").order_by("title")
       response = TemplateResponse(request, "books.html", {"rows": rows})
       return stream_ui_response(request, response, defer_key="defer_rows")
   ```

3. **`templatetags/rows.py` · Template tag in an installed app**

   ```python
   from django import template
   from django_template_streaming import render_deferred_template

   register = template.Library()


   @register.simple_tag(takes_context=True)
   def render_rows(context):
       return render_deferred_template(context, "rows.html", defer_key="defer_rows", values={"rows": context["rows"]})
   ```

4. **`templates/books.html`**

   ```html
   {% load rows %}
   <h1>Books by Jane Austen</h1>
   <ul>{% render_rows %}</ul>
   ```

5. **`templates/rows.html`**

   ```html
   {% for row in rows %}<li>{{ row.title }}</li>{% endfor %}
   ```

6. **`settings.py` · Optional gzip compression**

   ```python
   MIDDLEWARE = ["django_template_streaming.UIGZipMiddleware", *MIDDLEWARE]
   ```

```mermaid
flowchart LR
    A["TemplateResponse"] --> B["Opening HTML"] --> C["Deferred HTML"] --> D["Closing HTML"]
```

| Request | Response |
|---|---|
| Successful GET under ASGI with `DEBUG=False` and one deferred section | The browser receives the heading, then the rows and closing HTML |
| Browser requests gzip | `UIGZipMiddleware` compresses each chunk and sets `Vary: Accept-Encoding` |
| WSGI, debug mode, range requests or a repeated section | Django renders the page in full |

![The compressed response contains the same four books](https://raw.githubusercontent.com/ArchiveBox/django-template-streaming/main/docs/images/gzip.png)

A callback that computes an `ETag` needs the complete document to identify a particular version of the page. The [catalog example](https://github.com/ArchiveBox/django-template-streaming/blob/main/tests/test_settings_stream.py) shows how that same view returns the full HTML for this case.

![The complete catalog page has an ETag and a length of 143 bytes](https://raw.githubusercontent.com/ArchiveBox/django-template-streaming/main/docs/images/buffered.png)

[ArchiveBox settings pages](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/core/settings_stream.py) · [Django TemplateResponse](https://docs.djangoproject.com/en/5.2/ref/template-response/) · django-render-block ([PyPI](https://pypi.org/project/django-render-block/), [GitHub](https://github.com/clokep/django-render-block))

## API Reference

[`defer_key`](#defer_key) · [`render_deferred_template`](#render_deferred_template) · [`stream_ui_response`](#stream_ui_response) · [`UIGZipMiddleware`](#uigzipmiddleware)

### `defer_key`

Choose one context key for the [view and template tag](https://github.com/ArchiveBox/django-template-streaming/blob/main/tests/test_settings_stream.py#L30).
In the [page template](https://github.com/ArchiveBox/django-template-streaming/blob/main/tests/templates/books.html), call the tag once where the [deferred fragment](https://github.com/ArchiveBox/django-template-streaming/blob/main/tests/templates/rows.html) belongs.

[`stream_ui_response`](#stream_ui_response) puts a function under that key for the current response.
[`render_deferred_template`](#render_deferred_template) uses it to register the fragment. The browser receives
the opening HTML, the fragment and the closing HTML in one request.

### `render_deferred_template`

[`from django_template_streaming import render_deferred_template`](https://github.com/ArchiveBox/django-template-streaming/blob/main/django_template_streaming/__init__.py#L35)

Call from a custom template tag at the point where the slower section belongs. Use the same `defer_key` as [`stream_ui_response`](#stream_ui_response).

The tag keeps the current template variables for later rendering. Supply a function as `values` to fetch the section's
data only when it renders. If streaming is unavailable, the tag renders it immediately.

For example, count the books by language after sending the catalog heading.

```python
from django.db.models import Count


@register.simple_tag(takes_context=True)
def language_totals(context):
    rows = context["rows"]
    return render_deferred_template(
        context,
        "totals.html",
        defer_key="defer_rows",
        values=lambda: {"totals": list(rows.order_by().values("language").annotate(count=Count("pk")))},
    )
```

### `stream_ui_response`

[`from django_template_streaming import stream_ui_response`](https://github.com/ArchiveBox/django-template-streaming/blob/main/django_template_streaming/__init__.py#L64)

Call in a view before returning an unrendered `TemplateResponse` to display the start of a page sooner.

For eligible ASGI requests with `DEBUG=False`, the function adds `defer_key` to the response context.
When Django renders the page, the browser receives the opening HTML before the section marked by [`render_deferred_template`](#render_deferred_template).
Set cookies and headers before this section runs.

- `on_stream` receives the streaming response. Use it to record which requests streamed.
- `template_path`, `template_dirs`, `middleware_chains` and `installed_apps` let you opt in only the configurations you’ve checked. This is useful when one installation overrides a shared template.

### `UIGZipMiddleware`

[`from django_template_streaming import UIGZipMiddleware`](https://github.com/ArchiveBox/django-template-streaming/blob/main/django_template_streaming/__init__.py#L195)

Add this class to `MIDDLEWARE` to send compressed page sections as they become available.

When a browser accepts gzip, Django compresses each chunk of an asynchronous response and updates the response headers.
The browser can display the first chunk while the server prepares the next one.
