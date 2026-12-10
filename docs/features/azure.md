# Running Baloo on Azure OpenAI (Foundry)

This guide covers running every Baloo agent on OpenAI models deployed in [Azure AI Foundry](https://ai.azure.com) (or a classic Azure OpenAI resource). For the conceptual model (providers, tiers, short names) see [Model Configuration](models.md); for the variable reference see [Configuration](../configuration.md#azure-openai-foundry).

Azure is a built-in PI provider (`azure`), so Baloo adds no request code of its own. It selects the provider, picks the tier model, and passes the `AZURE_OPENAI_*` variables through to the sandboxed PI subprocess. Authentication is by API key.

## Default models

| Tier | Short names | Model |
|---|---|---|
| Economy | `flash`, `haiku` | `gpt-6-luna` |
| Standard | `sonnet`, `standard` | `gpt-6-sol` |
| Premium | `opus`, `premium` | `gpt-6-astra` |

Any model in PI's Azure catalog also works as a bare ID (`AGENT_MODEL=gpt-4.1-mini`). List them with `pi --list-models azure`.

## Step 1 — Deploy the models

In Foundry, deploy each model Baloo will use. A review run touches up to three tiers (economy for FP verification and thread replies, standard for reviews, and whatever the coding standards judge and documentation drift agents are set to), so deploy at least the economy and standard models.

Baloo sends PI's catalog ID (for example `gpt-6-sol`) as the deployment name. If your deployments have other names, map them (Step 2).

## Step 2 — Configure

```bash
AGENT_PROVIDER=azure
AGENT_MODEL=sonnet
AZURE_OPENAI_API_KEY=...
AZURE_OPENAI_BASE_URL=https://<resource>.cognitiveservices.azure.com/
# Only when deployment names differ from the model IDs:
# AZURE_OPENAI_DEPLOYMENT_NAME_MAP=gpt-6-luna=baloo-luna,gpt-6-sol=baloo-sol
```

- **Endpoint.** Use the resource endpoint from the Foundry or Azure portal. Hosts ending in `.cognitiveservices.azure.com`, `.openai.azure.com`, or `.ai.azure.com` are accepted as-is; PI appends `/openai/v1`. Instead of the URL you can set `AZURE_OPENAI_RESOURCE_NAME=<resource>`, which builds `https://<resource>.openai.azure.com/openai/v1`.
- **API version.** Leave `AZURE_OPENAI_API_VERSION` unset. PI calls Azure's `v1` API, and a dated version copied from a portal snippet (such as `2024-10-21`) is rejected with `400 API version not supported`.
- **Deployment map.** A comma-separated list of `model-id=deployment-name` pairs. Models not listed use their ID as the deployment name.

These variables are environment-only; they cannot be set from the dashboard. `AGENT_PROVIDER` and `AGENT_MODEL` can be changed there at runtime once the variables are in place.

## Step 3 — Verify

Open the dashboard's Settings page and run the provider smoke test, or start a review and check the logs. A working setup logs `Smoke test passed for azure/<model>`.

## Cost reporting

Dashboard costs are estimates from PI's catalog prices for the model ID, which match OpenAI's list prices. They do not reflect Azure discounts, provisioned throughput, or regional pricing; use Azure Cost Management for billed amounts.

## Troubleshooting

| Error | Cause |
|---|---|
| `Azure OpenAI base URL is required` | Neither `AZURE_OPENAI_BASE_URL` nor `AZURE_OPENAI_RESOURCE_NAME` is set. |
| `400 API version not supported` | `AZURE_OPENAI_API_VERSION` is set to a dated version. Unset it. |
| `404 DeploymentNotFound` | No deployment has the model's ID as its name. Deploy it or add it to `AZURE_OPENAI_DEPLOYMENT_NAME_MAP`. |
| `401` | Wrong key, or a key from another resource than the endpoint. |
