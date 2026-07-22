from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from .utils import get_route_data


class RouteView(APIView):
    """
    POST /api/route/

    Body: {"start": "City, State", "finish": "City, State"}

    Returns route geometry, optimal fuel stops, total fuel cost, and distance.
    """

    def post(self, request):
        start = (request.data.get("start") or "").strip()
        finish = (request.data.get("finish") or "").strip()

        if not start or not finish:
            return Response(
                {"error": "Both 'start' and 'finish' fields are required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if start.lower() == finish.lower():
            return Response(
                {"error": "'start' and 'finish' cannot be the same location."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            result = get_route_data(start, finish)
        except ValueError as exc:
            return Response(
                {"error": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(result, status=status.HTTP_200_OK)
