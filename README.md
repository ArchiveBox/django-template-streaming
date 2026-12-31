# django-template-streaming

[![Tests](https://github.com/ArchiveBox/django-template-streaming/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-template-streaming/actions/workflows/tests.yml)
![Django 5.2+](https://img.shields.io/badge/Django-5.2%2B-0C4B33?logo=django&logoColor=white)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-306998?logo=python&logoColor=white)

🌊 Let a browser display the start of a Django page while the server renders a slower section. The opening HTML, deferred content and closing HTML arrive in one HTTP response. This helps when a large list or report would otherwise delay the whole page.

![The heading, four Jane Austen titles and the closing HTML arrive separately](https://raw.githubusercontent.com/ArchiveBox/django-template-streaming/main/docs/images/chunks.png)

1. **Install**

   ```sh
   uv add git+https://github.com/ArchiveBox/django-template-streaming.git
   ```

2. **`views.py` · Defer one block of HTML**

   ```python
   from django.template.response import TemplateResponse
   from django_template_streaming import stream_ui_response


   def render_list(request, queryset):
       response = TemplateResponse(request, "list.html", {"rows": queryset})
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

4. **`templates/list.html`**

   ```html
   {% load rows %}
   <h1>Results</h1>
   <ul>{% render_rows %}</ul>
   ```

5. **`templates/rows.html`**

   ```html
   {% for row in rows %}<li>{{ row }}</li>{% endfor %}
   ```

6. **`settings.py` · Optional gzip compression**

   ```python
   MIDDLEWARE = ["django_template_streaming.UIGZipMiddleware", *MIDDLEWARE]
   ```

```mermaid
flowchart LR
    A["TemplateResponse"] --> B["Opening HTML"] --> C["Deferred HTML"] --> D["Closing HTML"]
```

- **Streaming** · ASGI server, `DEBUG = False`, successful GET request and one deferred block per page.
- **Headers and cookies** · The browser receives these before the deferred [rows](https://github.com/ArchiveBox/django-template-streaming/blob/main/tests/templates/rows.html) render.
- **Compression** · `UIGZipMiddleware` compresses each piece of the stream and other eligible responses across the site.

![The compressed response contains the same four books](https://raw.githubusercontent.com/ArchiveBox/django-template-streaming/main/docs/images/gzip.png)

Django renders the complete page under WSGI, in debug mode, for range requests or when a callback needs the full HTML. The [working example](https://github.com/ArchiveBox/django-template-streaming/blob/main/tests/test_settings_stream.py) uses the entire page to calculate an `ETag`, a value browsers use to detect changes.

![The complete catalog page has an ETag and a length of 143 bytes](https://raw.githubusercontent.com/ArchiveBox/django-template-streaming/main/docs/images/buffered.png)

[Django TemplateResponse](https://docs.djangoproject.com/en/5.2/ref/template-response/) · django-render-block ([PyPI](https://pypi.org/project/django-render-block/), [GitHub](https://github.com/clokep/django-render-block))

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

```python
render_deferred_template(
    context, template_name, *, defer_key, values, prepare_key=None,
)
```

### `stream_ui_response`

[`from django_template_streaming import stream_ui_response`](https://github.com/ArchiveBox/django-template-streaming/blob/main/django_template_streaming/__init__.py#L64)

Call in a view before returning an unrendered `TemplateResponse` to display the start of a page sooner.

For eligible ASGI requests with `DEBUG=False`, the function adds `defer_key` to the response context.
When Django renders the page, the browser receives the opening HTML before the section marked by [`render_deferred_template`](#render_deferred_template).
Set cookies and headers before this section runs.

```python
stream_ui_response(
    request, response, *, defer_key, on_stream=None, template_path=None,
    template_dirs=None, middleware_chains=None, installed_apps=None,
)
```

### `UIGZipMiddleware`

[`from django_template_streaming import UIGZipMiddleware`](https://github.com/ArchiveBox/django-template-streaming/blob/main/django_template_streaming/__init__.py#L195)

Add this class to `MIDDLEWARE` to send compressed page sections as they become available.

When a browser accepts gzip, Django compresses each chunk of an asynchronous response and updates the response headers.
The browser can display the first chunk while the server prepares the next one.
