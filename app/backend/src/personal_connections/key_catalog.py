"""Ordered API products. Only fixed destinations can receive a managed key."""

from dataclasses import dataclass

from opencode.models import PROVIDERS

from . import contracts as dto


@dataclass(frozen=True)
class Product:
    name: str
    url: str
    models: tuple[str, ...] = ()
    official: str | None = None
    coding_plan: bool = False

    @property
    def targets(self):
        if self.coding_plan:
            return ["opencode"]
        return ([self.official] if self.official else []) + ["opencode", "dsh"]


# Order is editorial. Region and billing products never fall back to each other.
PRODUCTS = {
    "deepseek": Product("DeepSeek", "https://api.deepseek.com"),
    "openai": Product(
        "OpenAI", "https://api.openai.com/v1", ("gpt-4.1-mini", "gpt-4.1"), "codex"
    ),
    "google": Product(
        "Google Gemini",
        "https://generativelanguage.googleapis.com/v1beta/openai",
        ("gemini-3.5-flash", "gemini-3.5-flash-lite"),
        "antigravity",
    ),
    "anthropic": Product(
        "Anthropic Claude",
        "https://api.anthropic.com",
        ("claude-sonnet-4-6", "claude-haiku-4-5"),
    ),
    "alibaba-cn": Product(
        "通义千问 · 国内",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
        ("qwen-plus", "qwen-flash"),
    ),
    "alibaba": Product(
        "通义千问 · 国际",
        "https://dashscope-intl.aliyuncs.com/compatible-mode/v1",
        ("qwen-plus", "qwen-flash"),
    ),
    "alibaba-coding-plan-cn": Product(
        "千问 Coding Plan · 国内",
        "https://coding.dashscope.aliyuncs.com/v1",
        ("qwen3.6-plus", "qwen3.5-plus"),
        coding_plan=True,
    ),
    "alibaba-coding-plan": Product(
        "千问 Coding Plan · 国际",
        "https://coding-intl.dashscope.aliyuncs.com/v1",
        ("qwen3.6-plus", "qwen3.5-plus"),
        coding_plan=True,
    ),
    "zhipuai": Product(
        "智谱 GLM · 国内", "https://open.bigmodel.cn/api/paas/v4", ("glm-5", "glm-4.7")
    ),
    "zai": Product(
        "Z.AI GLM · 国际", "https://api.z.ai/api/paas/v4", ("glm-5", "glm-4.7")
    ),
    "zhipuai-coding-plan": Product(
        "智谱 GLM Coding Plan · 国内",
        "https://open.bigmodel.cn/api/coding/paas/v4",
        ("glm-5.2", "glm-4.7"),
        coding_plan=True,
    ),
    "zai-coding-plan": Product(
        "Z.AI GLM Coding Plan · 国际",
        "https://api.z.ai/api/coding/paas/v4",
        ("glm-5.2", "glm-4.7"),
        coding_plan=True,
    ),
    "moonshotai-cn": Product(
        "Kimi · 国内", "https://api.moonshot.cn/v1", ("kimi-k2.6", "kimi-k3")
    ),
    "moonshotai": Product(
        "Kimi · 国际", "https://api.moonshot.ai/v1", ("kimi-k2.6", "kimi-k3")
    ),
    "minimax-cn": Product(
        "MiniMax · 国内", "https://api.minimaxi.com/v1", ("MiniMax-M4", "MiniMax-M3")
    ),
    "minimax": Product(
        "MiniMax · 国际", "https://api.minimax.io/v1", ("MiniMax-M4", "MiniMax-M3")
    ),
    "openrouter": Product(
        "OpenRouter",
        "https://openrouter.ai/api/v1",
        ("openrouter/auto", "deepseek/deepseek-v4-flash"),
    ),
    "siliconflow-cn": Product(
        "硅基流动 · 国内",
        "https://api.siliconflow.cn/v1",
        ("deepseek-ai/DeepSeek-V3.2", "Qwen/Qwen3-32B"),
    ),
    "siliconflow": Product(
        "SiliconFlow · 国际",
        "https://api.siliconflow.com/v1",
        ("deepseek-ai/DeepSeek-V3.2", "Qwen/Qwen3-32B"),
    ),
    "volcengine": Product(
        "火山方舟",
        "https://ark.cn-beijing.volces.com/api/v3",
        ("doubao-seed-2-2-turbo-261215",),
    ),
    "xai": Product("xAI Grok", "https://api.x.ai/v1", ("grok-4.3", "grok-4.6")),
    "xiaomi": Product(
        "小米 MiMo",
        "https://api.xiaomimimo.com/v1",
        ("mimo-v2.6-flash", "mimo-v2.6-pro"),
    ),
    "opencode": Product(
        "OpenCode Zen",
        "https://opencode.ai/inference/openai/v1",
        ("deepseek-v4-pro", "deepseek-v4.1-flash"),
    ),
    "opencode-go": Product(
        "OpenCode Go",
        "https://opencode.ai/inference/go/openai/v1",
        ("deepseek-v4-pro", "glm-5.3"),
    ),
    "nvidia": Product(
        "NVIDIA",
        "https://integrate.api.nvidia.com/v1",
        ("moonshotai/kimi-k3.1-pro", "nvidia/nemotron-3-ultra-550b-a55b"),
    ),
    "groq": Product(
        "Groq",
        "https://api.groq.com/openai/v1",
        ("openai/gpt-oss-120b", "openai/gpt-oss-20b"),
    ),
    "mistral": Product(
        "Mistral",
        "https://api.mistral.ai/v1",
        ("mistral-small-latest", "mistral-large-latest"),
    ),
}


def connection(h, provider, key):
    product = PRODUCTS[provider]
    if h == product.official:
        return dto.OfficialKey(alias=product.name, key=key)
    if h == "opencode":
        if provider in ("opencode", "opencode-go"):
            return dto.OpenCode(kind="console", alias=product.name, key=key)
        if provider in PROVIDERS:
            return dto.OpenCode(
                kind="provider", provider=provider, alias=product.name, key=key
            )
        return dto.OpenCode(
            kind="custom",
            alias=product.name,
            key=key,
            base_url=product.url,
            model_id=product.models[0],
        )
    if provider == "deepseek":
        return dto.Dsh(kind="api_key", alias=product.name, key=key)
    return dto.Dsh(
        kind="custom",
        alias=product.name,
        key=key,
        base_url=product.url,
        protocol="anthropic_messages" if provider == "anthropic" else "openai_chat",
        models=[dto.Native(id=m) for m in product.models],
    )
