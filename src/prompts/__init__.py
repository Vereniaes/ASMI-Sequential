# Todo:
# -> export standalone per-agent prompt constants for ASMI Sequential

from src.prompts.analyzer_prompt import ANALYZER_SYSTEM_PROMPT, ANALYZER_USER_TEMPLATE
from src.prompts.critic_prompt import CRITIC_SYSTEM_PROMPT, CRITIC_USER_TEMPLATE
from src.prompts.doc_prompt import DOC_SYSTEM_PROMPT, DOC_USER_TEMPLATE
from src.prompts.schema_catalog import STRUCTURED_SCHEMA_CATALOG
from src.prompts.sql_prompt import SQL_SYSTEM_PROMPT, SQL_USER_TEMPLATE
from src.prompts.synthesizer_prompt import SYNTHESIZER_SYSTEM_PROMPT, SYNTHESIZER_USER_TEMPLATE

__all__ = [
    "STRUCTURED_SCHEMA_CATALOG",
    "ANALYZER_SYSTEM_PROMPT",
    "ANALYZER_USER_TEMPLATE",
    "SQL_SYSTEM_PROMPT",
    "SQL_USER_TEMPLATE",
    "DOC_SYSTEM_PROMPT",
    "DOC_USER_TEMPLATE",
    "CRITIC_SYSTEM_PROMPT",
    "CRITIC_USER_TEMPLATE",
    "SYNTHESIZER_SYSTEM_PROMPT",
    "SYNTHESIZER_USER_TEMPLATE",
]
