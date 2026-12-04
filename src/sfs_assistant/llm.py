from openai import AsyncOpenAI

from .config import settings


class LLM:
    def __init__(self):
        self.client = AsyncOpenAI(
            base_url=settings.llm_base_url or None,
            api_key=settings.llm_api_key,
            timeout=120.0,
            max_retries=2,
        )

    @property
    def configured(self):
        return bool(settings.llm_base_url)

    async def stream(self, messages):
        response = await self.client.chat.completions.create(
            model=settings.llm_name,
            messages=messages,
            temperature=settings.temperature,
            max_tokens=settings.max_tokens,
            stream=True,
        )
        async for event in response:
            if event.choices and event.choices[0].delta and event.choices[0].delta.content:
                yield event.choices[0].delta.content

    async def complete(self, messages, max_tokens=None, temperature=None):
        response = await self.client.chat.completions.create(
            model=settings.llm_name,
            messages=messages,
            temperature=settings.temperature if temperature is None else temperature,
            max_tokens=max_tokens or settings.max_tokens,
        )
        return (response.choices[0].message.content or "").strip()
