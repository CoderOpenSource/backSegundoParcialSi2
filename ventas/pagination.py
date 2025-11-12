# ventas/pagination.py
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

class CustomPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 1000   # 👈 súbelo (o 10000 si quieres)

    def get_paginated_response(self, data):
        return Response({
            'total_paginas': self.page.paginator.num_pages,
            'pagina_actual': self.page.number,
            'total_registros': self.page.paginator.count,
            'resultados': data,
        })
