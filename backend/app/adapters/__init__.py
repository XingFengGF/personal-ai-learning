"""External vendor adapters.

This is the ONLY package allowed to import vendor SDKs (openai, anthropic,
google.generativeai, ...). Business modules depend on ``app.kernel.contracts``
and receive an adapter implementation via the service registry.
"""