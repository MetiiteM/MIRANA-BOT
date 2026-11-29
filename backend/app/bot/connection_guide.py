from aiogram.types import InlineKeyboardButton, Message

from app.bot.views import BotContext, BotViews
from app.services import connection_guide
from app.services.bot_content import clip_text


async def show_guide(
    message: Message,
    ctx: BotContext,
    views: BotViews,
    parent_id: int = 0,
    app_id: str = "",
) -> None:
    async with views.sessions() as db:
        apps = await connection_guide.apps(db)
    language = ctx.user.language
    app = next((entry for entry in apps if entry.id == app_id), None)
    if app is not None:
        rows = [
            [
                InlineKeyboardButton(
                    text=await views.texts.render("guide_download", language, html=False),
                    url=app.download_url,
                )
            ]
        ]
        if app.instructions_url:
            rows.append(
                [
                    InlineKeyboardButton(
                        text=await views.texts.render("guide_instructions", language, html=False),
                        url=app.instructions_url,
                    )
                ]
            )
        rows.append(
            [
                InlineKeyboardButton(
                    text=await views.texts.render("back", language, html=False),
                    callback_data=views.sign(message, ctx, "c", f"g:{parent_id}"),
                )
            ]
        )
        platform = await views.texts.render(f"guide_platform_{app.platform}", language, html=False)
        description = (
            app.description_en if language == "en" and app.description_en else app.description
        )
        await views.send(
            message,
            ctx,
            "guide_app_details",
            {"platform": platform, "description": description},
            rows,
            heading=app.name,
        )
        return

    buttons = []
    for entry in apps:
        platform = await views.texts.render(
            f"guide_platform_{entry.platform}", language, html=False
        )
        buttons.append(
            [
                InlineKeyboardButton(
                    text=clip_text(f"{platform} · {entry.name}", 64),
                    callback_data=views.sign(message, ctx, "c", f"g:{parent_id}:{entry.id}"),
                )
            ]
        )
    buttons.append(await views.back_button(message, ctx, parent_id or None))
    await views.send(message, ctx, "guide", rows=buttons)
