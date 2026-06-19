from playwright.async_api import Page
from domain.models import FormDefinition, FormPayload


class FormFiller:
    def __init__(self, page: Page, definition: FormDefinition):
        self.page = page
        self.definition = definition

    async def fill(self, payload: FormPayload) -> None:
        for logical_name, value in payload.values.items():
            if logical_name not in self.definition.fields:
                raise ValueError(f"Unknown field '{logical_name}' — not in FormDefinition")

            locator_def = self.definition.fields[logical_name]

            # Wait for Livewire-injected options before attempting to fill
            if locator_def.wait_for:
                await self.page.wait_for_selector(
                    locator_def.wait_for,
                    state="attached",
                    timeout=10_000,
                )

            locator = self.page.locator(locator_def.selector)

            match locator_def.fill_method:
                case "fill":
                    await locator.fill(str(value))
                case "select":
                    await locator.select_option(str(value))
                case "check":
                    await locator.set_checked(bool(value))
                case "upload":
                    await locator.set_input_files(str(value))
                case unknown:
                    raise ValueError(f"Unknown fill_method: {unknown}")
