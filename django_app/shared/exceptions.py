from rest_framework.exceptions import APIException
from rest_framework import status

class FeatureException(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = 'A feature error occurred.'
    default_code = 'feature_error'
