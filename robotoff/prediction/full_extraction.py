import enum
import json
import os
from urllib.parse import urlparse

from pydantic import BaseModel, Field
from pydantic_ai import Agent, BinaryContent, NativeOutput, PromptedOutput
from pydantic_ai.capabilities import Thinking
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai_compatible import OpenAICompatibleProvider
from pydantic_ai.providers.openrouter import OpenRouterProvider
from pydantic_ai.settings import ThinkingLevel

from robotoff import settings

LLM_SCHEMA_VERSION = "1.0"


class IngredientList(BaseModel):
    language: str = Field(
        description="Language (ISO 639-1 code) of the ingredient list"
    )
    ingredients: str = Field(
        description="Full ingredient list text. The ingredient text should not include "
        "any prefix such as 'Ingredients:' or 'Ingredients list:'. It should only "
        "include the actual list of ingredients. Allergen mentions should be included "
        "in the ingredient list if they are present on the packaging. "
        "Do *NOT* reconstruct missing parts of "
        "the ingredient list if it cannot be read entirely because of truncation,  "
        "occlusion or glare, just return the readable part of the ingredient list.",
    )
    not_fully_readable: bool = Field(
        description="Whether the ingredient list is not fully readable due to truncation, "
        "occlusion or glare.",
    )


class BaseProductInfoExtraction(BaseModel):
    ingredients: list[IngredientList] = Field(
        description="List of ingredient lists in different languages. If no ingredient list is "
        "present, return an empty list.",
    )
    comment: str | None = Field(
        description="A free-text form, for any additional comment about the extraction, such as missing "
        "information or uncertainties.",
    )


class FoodProductInfoExtractionResponseModel(BaseProductInfoExtraction):
    pass


def get_model_provider(name: str = "scaleway"):
    """Get the model provider based on the OPENAI_BASE_URL envvar.

    Args:
        name: name of the LLM provider, in case the provider is not
        Open Router. Defaults to 'scaleway'.
    Returns:
        The model provider instance.

    Raises:
        ValueError: If OPENAI_BASE_URL envvar is not set.
    """
    base_url = os.getenv("OPENAI_BASE_URL")
    if not base_url:
        raise ValueError("OPENAI_BASE_URL envvar is required")

    parsed_base_url = urlparse(base_url)
    if (
        parsed_base_url.scheme == "https"
        and parsed_base_url.hostname == "openrouter.ai"
    ):
        return OpenRouterProvider(api_key=settings.OPENAI_API_KEY)
    return OpenAICompatibleProvider(
        name=name, base_url=base_url, api_key=settings.OPENAI_API_KEY
    )


class OutputMode(enum.StrEnum):
    native = enum.auto()
    prompted = enum.auto()
    native_prompted = enum.auto()


def build_instructions(image: bytes, media_type: str = "image/jpeg"):
    DEFAULT_INSTRUCTIONS = (
        "Extract all relevant information from this product packaging photo."
    )
    return [DEFAULT_INSTRUCTIONS, BinaryContent(data=image, media_type=media_type)]


def extract(
    image: bytes,
    image_media_type: str,
    model: str = settings.LLM_PRODUCT_EXTRACTION_MODEL,
    output_mode: OutputMode = OutputMode.native_prompted,
    thinking_level: ThinkingLevel = True,
):
    chat_model = OpenAIChatModel(model, provider=get_model_provider())
    base_output_type = FoodProductInfoExtractionResponseModel
    output_type = (
        NativeOutput(base_output_type)
        if output_mode in (OutputMode.native, OutputMode.native_prompted)
        else PromptedOutput(base_output_type)
    )
    system_prompt = (
        (
            "The response must be formatted as JSON, and follow this JSON schema:\n"
            f"{json.dumps(base_output_type.model_json_schema())}"
        )
        if output_mode is OutputMode.native_prompted
        else ()
    )
    agent = Agent(
        chat_model,
        output_type=output_type,
        system_prompt=system_prompt,
        capabilities=[Thinking(effort=thinking_level)],
    )
    return agent.run_sync(user_prompt=build_instructions(image, image_media_type))
