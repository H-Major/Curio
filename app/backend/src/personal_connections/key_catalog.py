"""Key-only presets with a fixed endpoint, protocol and an initial model route.

A provider with a user-specific endpoint, deployment ID or extra auth fields
belongs in custom connections unless a separate key-only route is documented.
"""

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
        ("glm-5.3-flash", "glm-5.4"),
        coding_plan=True,
    ),
    "moonshotai-cn": Product(
        "Kimi · 国内", "https://api.moonshot.cn/v1", ("kimi-k2.6", "kimi-k3")
    ),
    "moonshotai": Product(
        "Kimi · 国际", "https://api.moonshot.ai/v1", ("kimi-k3",)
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
    "tencent-tokenhub": Product(
        "腾讯云 TokenHub", "https://tokenhub.tencentmaas.com/v1", ("hy4",)
    ),
    "baidu-qianfan": Product(
        "百度千帆 · 全资源 Key",
        "https://qianfan.baidubce.com/v2",
        ("ernie-5.5-flash-preview",),
    ),
    "stepfun": Product("阶跃星辰 · 国内", "https://api.stepfun.com/v1", ("step-5",)),
    "stepfun-ai": Product(
        "StepFun · 国际", "https://api.stepfun.ai/v1", ("step-3.5-flash",)
    ),
    "longcat": Product(
        "美团 LongCat", "https://api.longcat.chat/openai/v1", ("LongCat-2.0",)
    ),
    "ant-ling": Product("蚂蚁百灵", "https://api.ant-ling.com/v1", ("Ling-3.3-flash",)),
    "meta": Product("Meta Model API", "https://api.meta.ai/v1", ("muse-spark-1.3",)),
    "cohere": Product(
        "Cohere", "https://api.cohere.ai/compatibility/v1", ("command-a-plus-05-2026",)
    ),
    "cerebras": Product("Cerebras", "https://api.cerebras.ai/v1", ("qwen-3.8-27b",)),
    "amazon-bedrock-us-east-1": Product(
        "Amazon Bedrock · 美东",
        "https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1",
        ("us.amazon.ergo-1.0", "openai.gpt-oss-120b-1:0"),
    ),
    "baichuan": Product(
        "百川智能", "https://api.baichuan-ai.com/v1", ("Baichuan4-Turbo",)
    ),
    "sensenova": Product(
        "商汤日日新 Token Plan",
        "https://token.sensenova.cn/v1",
        ("sensenova-6.8-flash-lite",),
    ),
    "spark": Product("讯飞星火", "https://spark-api-open.xf-yun.com/v1", ("4.0Ultra",)),
    "modelbest": Product(
        "面壁智能 MiniCPM", "https://api.modelbest.cn/v1", ("MiniCPM5-15B-A2.5B",)
    ),
    "perplexity-orchestrator": Product(
        "Perplexity Orchestrator",
        "https://api.perplexity.ai/orchestrator/v1",
        ("perplexity/deepseek-v4.1-flash-1214",),
    ),
    "upstage": Product("Upstage Solar", "https://api.upstage.ai/v1", ("solar-pro-4",)),
    "reka": Product("Reka", "https://api.reka.ai/v1", ("reka-flash-3",)),
    "sakana": Product("Sakana AI", "https://api.sakana.ai/v1", ("fugu",)),
    "aionlabs": Product(
        "Aion Labs", "https://api.aionlabs.ai/v1", ("aion-labs/aion-2.0",)
    ),
    "morph": Product("Morph", "https://api.morphllm.com/v1", ("morph-v3-large",)),
    "relace": Product(
        "Relace",
        "https://models.relace.ai/v1",
        ("deepseek-ai/DeepSeek-V4.1-Flash-1214",),
    ),
    "poolside": Product(
        "Poolside", "https://inference.poolside.ai/v1", ("poolside/laguna-xs-2.1",)
    ),
    "prime-intellect": Product(
        "Prime Intellect", "https://api.pinference.ai/api/v1", ("z-ai/glm-5.3",)
    ),
    "subq": Product("Subquadratic", "https://api.subq.ai/v1", ("subq-savant-1.5",)),
    "arcee": Product(
        "Arcee AI", "https://api.arcee.ai/api/v1", ("trinity-large-thinking",)
    ),
    "liquid-ai": Product(
        "Liquid AI", "https://api.liquid.ai/openai/v1", ("lfm3-1.7b",)
    ),
    "perceptron": Product(
        "Perceptron", "https://api.perceptron.inc/v1", ("perceptron-mk1.5",)
    ),
    "deepinfra": Product(
        "DeepInfra", "https://api.deepinfra.com/v1/openai", ("microsoft/phi-4",)
    ),
    "parasail": Product(
        "Parasail", "https://api.parasail.io/v1", ("Olmo-3-32B-Think",)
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
