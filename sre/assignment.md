(base) Diogos-MacBook-Air:sre diogocsilva12$ curl -s -D - -o out.bin http://localhost:3000/ && file out.bin
HTTP/1.1 200 OK
Accept-Ranges: bytes
Content-Length: 48353
Content-Type: image/png
Last-Modified: Thu, 03 Dec 2026 17:25:45 GMT
Date: Sun, 06 Dec 2026 10:09:18 GMT

out.bin: PNG image data, 1239 x 1754, 8-bit/color RGBA, non-interlaced
(base) Diogos-MacBook-Air:sre diogocsilva12$ 
(base) Diogos-MacBook-Air:sre diogocsilva12$ curl -s -D - -o out.bin http://localhost:3000/ && file out.bin
HTTP/1.1 200 OK
Accept-Ranges: bytes
Content-Length: 13264
Content-Type: application/pdf
Last-Modified: Thu, 03 Dec 2026 17:25:45 GMT
Date: Sun, 06 Dec 2026 10:09:21 GMT


give an input it spits a pdf or a image depending on the input.


Doing 200 requests it returned: 
(base) Diogos-MacBook-Air:sre diogocsilva12$ for i in $(seq 1 200); do
>   curl -s -o /dev/null -w '%{content_type} %{size_download}\n' http://localhost:3000/
> done | sort | uniq -c
  82 application/pdf 13264 
  26 application/pdf 22503 -> this being the corrupt one.
  92 image/png 48353 