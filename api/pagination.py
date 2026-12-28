from rest_framework.pagination import PageNumberPagination


class PagePagination(PageNumberPagination):
    """Lists arrive in pages: ?page=2, and optionally ?page_size=100."""

    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 500
