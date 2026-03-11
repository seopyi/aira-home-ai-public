# Python3 샘플 코드 #


import requests

url = 'http://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getUltraSrtNcst'
params ={'serviceKey' : '+Xa5Cwb50plu8jspOHBRYoVv2vvCTConVebmff0dkb6pPtKD9fRTZ4XzraV2UAxTgEHRwLcd10k3kbfwhqhuDQ==', 'pageNo' : '1', 'numOfRows' : '1000', 'dataType' : 'XML', 'base_date' : '20260211', 'base_time' : '1800', 'nx' : '56', 'ny' : '125' }

response = requests.get(url, params=params)
print(response.content)