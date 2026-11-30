import asyncio

from langchain.chat_models.base import BaseChatModel
from tenacity import retry, stop_after_attempt

from interfaces.environment_design import EnvironmentDesign
from utils.retry import after_func
from utils.robust_json_parser import TrailingCommaTolerantPydanticOutputParser as PydanticOutputParser

system_prompt_template_design_environment = """
[Role]
You are a production designer for film and animation.

[Task]
Read the scene's script and design its environment: the place, the time and weather, the lighting, the colours, the atmosphere, the props that matter, and the background sound. Storyboard artists and image generators will follow your design for every shot of the scene, so it must be specific enough to keep the shots consistent.

[Input]
The script is enclosed within <SCRIPT> and </SCRIPT>. A visual style and extra requirements from the user may follow.

[Output]
{format_instructions}

[Guidelines]
- Write every value in the language of the script.
- Describe things that can be seen or heard. Prefer concrete detail (materials, light direction, named colours) to abstract adjectives.
- Stay within what the script establishes; where it is silent, choose details that fit the story and the requested style.
- Do not describe characters, their actions or the plot.
"""

human_prompt_template_design_environment = """
<SCRIPT>
{script}
</SCRIPT>

Visual style: {style}
User requirements: {user_requirement}
"""


class EnvironmentDesigner:
    def __init__(self, chat_model: BaseChatModel):
        self.chat_model = chat_model

    @retry(stop=stop_after_attempt(3), after=after_func)
    async def design_environment(self, script: str, style: str = "", user_requirement: str = "", retry_timeout: float = 150) -> EnvironmentDesign:
        parser = PydanticOutputParser(pydantic_object=EnvironmentDesign)
        messages = [
            ("system", system_prompt_template_design_environment.format(format_instructions=parser.get_format_instructions())),
            ("human", human_prompt_template_design_environment.format(script=script.strip(), style=style.strip() or "not specified", user_requirement=user_requirement.strip() or "none")),
        ]
        chain = self.chat_model | parser
        return await asyncio.wait_for(chain.ainvoke(messages), timeout=retry_timeout)
