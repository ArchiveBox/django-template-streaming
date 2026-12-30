# django-template-streaming

[![Tests](https://github.com/ArchiveBox/django-template-streaming/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/ArchiveBox/django-template-streaming/actions/workflows/tests.yml)
![Django 5.2+](https://img.shields.io/badge/Django-5.2%2B-0C4B33?logo=django&logoColor=white)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-306998?logo=python&logoColor=white)

🌊 Let a browser display the start of a Django page while the server renders a slower section. The opening HTML, deferred content and closing HTML arrive in one HTTP response. This helps when a large list or report would otherwise delay the whole page.

![The heading, four Jane Austen titles and the closing HTML arrive separately](docs/images/chunks.png)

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
   from django.template.loader import render_to_string

   register = template.Library()


   @register.simple_tag(takes_context=True)
   def render_rows(context):
       def render():
           return render_to_string("rows.html", {"rows": context["rows"]})

       defer = context.get("defer_rows")
       return defer(render) if defer else render()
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
- **Headers and cookies** · The browser receives these before the deferred [rows](tests/templates/rows.html) render.
- **Compression** · `UIGZipMiddleware` compresses each piece of the stream and other eligible responses across the site.

![The compressed response contains the same four books](docs/images/gzip.png)

Django renders the complete page under WSGI, in debug mode, for range requests or when a callback needs the full HTML. The [working example](tests/test_settings_stream.py) uses the entire page to calculate an `ETag`, a value browsers use to detect changes.

![The complete catalog page has an ETag and a length of 143 bytes](docs/images/buffered.png)

[Django TemplateResponse](https://docs.djangoproject.com/en/5.2/ref/template-response/) · [ArchiveBox settings page](https://github.com/ArchiveBox/ArchiveBox/blob/dev/archivebox/core/settings_stream.py) · django-render-block ([PyPI](https://pypi.org/project/django-render-block/), [GitHub](https://github.com/clokep/django-render-block))
