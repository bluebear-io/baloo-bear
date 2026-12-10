# Running Baloo on Azure OpenAI (Foundry)

This guide covers running every Baloo agent on OpenAI models deployed in [Azure AI Foundry](https://ai.azure.com) (or a classic Azure OpenAI resource). For the conceptual model (providers, tiers, short names) see [Model Configuration](models.md); for the variable reference see [Configuration](../configuration.md#azure-openai-foundry).

Azure is a built-in PI provider (`azure`), so Baloo adds no request code of its own. It selects the provider, picks the tier model, and passes the `AZURE_OPENAI_*` variables through to the sandboxed PI subprocess. Authentication is by API key.

## Default models

| Tier | Short names | Model |
|---|---|---|
| Economy | `flash`, `haiku` | `gpt-6-luna` |
| Standard | `sonnet`, `standard` | `gpt-6-sol` |
| Premium | `opus`, `premium` | `gpt-6-astra` |

Any model in PI's Azure catalog also works as a bare ID (`AGENT_MODEL=gpt-4.1-mini`). List them with `pi --list-models azure`. Foundry models outside that catalog, such as Kimi, need [registering](#non-openai-foundry-models).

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

## Non-OpenAI Foundry models

Foundry also serves models PI's catalog does not list, such as `Kimi-K2.7-Code`. PI rejects an unknown model before sending anything, so name those deployments in `AZURE_FOUNDRY_MODELS` and Baloo registers them with PI:

```bash
AZURE_FOUNDRY_MODELS=Kimi-K2.7-Code
AGENT_MODEL=Kimi-K2.7-Code
```

- Use the **deployment name** exactly as Foundry shows it. List only models PI does not already know; a catalog model listed here loses its catalog settings and prices.
- Registered models are declared non-reasoning, so PI sends no `reasoning.effort` (Foundry rejects it for Kimi with `400 unsupported_parameter`). The model still reasons on its own, but `PI_THINKING_LEVEL` has no effect on it.
- Each is declared with a 131,072-token window and a 32,768-token output cap.
- **Costs report `$0`**: Foundry prices are not in PI's catalog. Use Azure Cost Management for these models.

Baloo writes the registration to `~/.baloo/pi-azure/models.json`, which needs `AZURE_OPENAI_BASE_URL` or `AZURE_OPENAI_RESOURCE_NAME`. `AZURE_FOUNDRY_MODELS` is environment-only.

### Mixing deployments across roles

Tier short names resolve to GPT-6 models. Every agent left on a short name needs that deployment, so if you have not deployed GPT-6, point each role at a deployment you have:

```bash
AGENT_MODEL=Kimi-K2.7-Code
FP_VERIFICATION_MODEL=gpt-4.1-mini
THREAD_AGENT_MODEL=gpt-4.1-mini
DOCUMENTATION_DRIFT_MODEL=gpt-4.1-mini
CODING_STANDARDS_MODEL=gpt-4.1-mini
```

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
| `Unknown model` / `Model not found` from pi | The deployment is outside PI's catalog. Add it to `AZURE_FOUNDRY_MODELS`. |
| `400 Unsupported parameter: 'reasoning.effort'` | A Foundry model is being sent a reasoning effort. Register it through `AZURE_FOUNDRY_MODELS`, which declares it non-reasoning. |
| `401` | Wrong key, or a key from another resource than the endpoint. |
