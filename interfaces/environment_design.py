from typing import List

from pydantic import BaseModel, Field


class EnvironmentDesign(BaseModel):
    """The look and feel of one scene's setting, fixed before shots are drawn."""

    title: str = Field(default="", description="A heading for the scene in a few words: the place, then time and look in brackets, e.g. 'Modern street (day, realistic warm tones)'.")
    location: str = Field(description="Where the scene takes place and what the space looks like: layout, architecture or terrain, scale.")
    time_and_weather: str = Field(description="Time of day, season and weather.")
    lighting: str = Field(description="Light sources, direction, quality and contrast.")
    color_palette: str = Field(description="The dominant colours and accents.")
    atmosphere: str = Field(description="The mood the setting should convey and what creates it.")
    key_props: List[str] = Field(default_factory=list, description="Objects and set dressing that must stay consistent across shots.")
    ambient_sound: str = Field(default="", description="The background sound of the place.")

    def brief(self) -> str:
        """One paragraph for prompts that must respect this design."""
        parts = [
            f"Location: {self.location}",
            f"Time and weather: {self.time_and_weather}",
            f"Lighting: {self.lighting}",
            f"Colour palette: {self.color_palette}",
            f"Atmosphere: {self.atmosphere}",
        ]
        if self.key_props:
            parts.append("Key props: " + "; ".join(self.key_props))
        if self.ambient_sound:
            parts.append(f"Ambient sound: {self.ambient_sound}")
        return " ".join(part.rstrip(".") + "." for part in parts)
