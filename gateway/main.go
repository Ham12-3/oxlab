package main

import (
	"log"
	"net/http"
	"net/url"
	"os"
	"time"
)

func main() {
	token := os.Getenv("RELAY_GATEWAY_TOKEN")
	if token == "" {
		log.Fatal("RELAY_GATEWAY_TOKEN is required")
	}

	upstreams := make(map[string]*http.Client)
	for _, name := range []string{"proxy-a", "proxy-b"} {
		upstreams[name] = &http.Client{
			Transport: &http.Transport{
				Proxy:                  http.ProxyURL(&url.URL{Scheme: "http", Host: name + ":8080"}),
				DisableCompression:     true,
				IdleConnTimeout:        30 * time.Second,
				MaxIdleConnsPerHost:    4,
				MaxResponseHeaderBytes: 16 * 1024,
			},
			Timeout:       4 * time.Second,
			CheckRedirect: rejectRedirect,
		}
	}

	server := &http.Server{
		Addr: ":8080",
		Handler: &gateway{
			control: controlClient{
				baseURL: "http://gateway-control:8001",
				token:   token,
				http: &http.Client{
					Transport:     &http.Transport{IdleConnTimeout: 30 * time.Second},
					Timeout:       4 * time.Second,
					CheckRedirect: rejectRedirect,
				},
			},
			upstreams: upstreams,
		},
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       8 * time.Second,
		WriteTimeout:      15 * time.Second,
		IdleTimeout:       30 * time.Second,
		MaxHeaderBytes:    16 * 1024,
	}
	log.Print("Relay gateway listening on port 8080")
	log.Fatal(server.ListenAndServe())
}

func rejectRedirect(_ *http.Request, _ []*http.Request) error {
	return http.ErrUseLastResponse
}
