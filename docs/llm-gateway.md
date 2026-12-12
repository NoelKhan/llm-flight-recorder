# Recording llm-gateway traffic

[llm-gateway](https://github.com/NoelKhan/llm-gateway) exports its spans over OTLP/HTTP protobuf when
`OTEL_EXPORTER_OTLP_ENDPOINT` is set, so the recorder receives them with no extra setup:

```bash
bin/flight-recorder serve                      # receiver on 127.0.0.1:4318
OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318 llm-gateway serve --config gateway.yaml
```

The gateway sends one batch per request after about 5 seconds (or on shutdown). Each request
shows up as a `gateway.chat` span with an `upstream.attempt` child per try, carrying
`llm.model` and `llm.tokens`, so the list shows model, tokens, latency and errors.

The gateway does not record prompts or answers, so these traces can't be flagged as
cases or replayed (`flag` returns 422). To replay, instrument the app that calls the gateway
with the SDK as well; both traces then appear side by side.

`tests/fixtures/gateway_export_{0,1}.pb` are two real exports captured this way.
