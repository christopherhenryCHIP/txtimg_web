import os
import io
from flask import Flask, render_template, request, send_file
from PIL import Image, ImageDraw, ImageFont

app = Flask(__name__)

# ---- constants ----
WIDTH = 1320
HEIGHT = 2868

FONT_DIR = "fonts"
FONTS = {
    "arial": os.path.join(FONT_DIR, "arial bold.ttf"),
    "times": os.path.join(FONT_DIR, "times new roman.ttf"),
}

DEFAULT_FONT = "arial"

# ---- helpers ----
def hex_to_rgb(hex_color):
    try:
        hex_color = hex_color.strip().lstrip("#")
        return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4))
    except Exception:
        return (0, 0, 0)

def generate_image(
    text,
    font_key,
    text_color="#000000",
    bg_color="#f5f0e6",
    text_size_percent=0.12,
    text_alpha=255,
    bg_alpha=255,
    line_spacing_percent=40,
    vertical_stretch_percent=100,
    stroke_enabled=False,
    stroke_color="#000000",
    stroke_width=8,
    shadow_enabled=False,
    shadow_color="#000000",
    shadow_x=20,
    shadow_y=20
):
    # ---- font selection (locked) ----
    font_path = FONTS.get(font_key, FONTS[DEFAULT_FONT])

    # ---- background ----
    bg_rgba = hex_to_rgb(bg_color) + (bg_alpha,)
    image = Image.new("RGBA", (WIDTH, HEIGHT), bg_rgba)

    # ---- text layer ----
    text_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(text_layer)

    # Keep effect values within sensible limits.
    stroke_width = max(0, min(100, int(stroke_width))) if stroke_enabled else 0
    shadow_x = max(-300, min(300, int(shadow_x)))
    shadow_y = max(-300, min(300, int(shadow_y)))

    text = text.replace("\r\n", "\n").replace("\r", "\n")

    # Find the largest font size that lets the longest line occupy
    # approximately 96% of the canvas width.
    lines = text.split("\n")
    max_font_size = WIDTH * 2
    low, high = 1, max_font_size
    fitted_font_size = 1

    while low <= high:
        candidate_size = (low + high) // 2
        candidate_font = ImageFont.truetype(font_path, candidate_size)
        longest_width = max(
            (draw.textbbox((0, 0), line or " ", font=candidate_font)[2]
             - draw.textbbox((0, 0), line or " ", font=candidate_font)[0])
            for line in lines
        )

        if longest_width + (stroke_width * 2) <= WIDTH * 0.96:
            fitted_font_size = candidate_size
            low = candidate_size + 1
        else:
            high = candidate_size - 1

    # text_size_percent is now a percentage of the fitted maximum:
    # 100% fills the width; smaller values scale the whole block down.
    font_size = max(1, int(fitted_font_size * text_size_percent))
    font = ImageFont.truetype(font_path, font_size)

    # Line spacing is an additional gap expressed as a percentage of font size.
    # 40% preserves the spacing used by the previous version.
    line_spacing = int(font_size * line_spacing_percent / 100)

    bbox = draw.multiline_textbbox(
        (0, 0),
        text,
        font=font,
        spacing=line_spacing,
        align="center",
        stroke_width=stroke_width
    )

    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]

    x = (WIDTH - text_width) / 2
    y = (HEIGHT - text_height) / 2

    draw.multiline_text(
        (x, y),
        text,
        font=font,
        fill=hex_to_rgb(text_color) + (text_alpha,),
        spacing=line_spacing,
        align="center",
        stroke_width=stroke_width,
        stroke_fill=hex_to_rgb(stroke_color) + (text_alpha,)
    )

    # Stretch the text vertically while keeping its horizontal width unchanged.
    # Resize the alpha channel separately to avoid colour fringes around the text.
    if vertical_stretch_percent != 100:
        stretched_height = max(1, int(round(HEIGHT * vertical_stretch_percent / 100)))
        stretched_alpha = text_layer.getchannel("A").resize(
            (WIDTH, stretched_height),
            Image.Resampling.LANCZOS
        )

        stretched_layer = Image.new(
            "RGBA",
            (WIDTH, stretched_height),
            hex_to_rgb(text_color) + (0,)
        )
        stretched_layer.putalpha(stretched_alpha)

        if stretched_height >= HEIGHT:
            top = (stretched_height - HEIGHT) // 2
            text_layer = stretched_layer.crop((0, top, WIDTH, top + HEIGHT))
        else:
            text_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
            y_offset = (HEIGHT - stretched_height) // 2
            text_layer.alpha_composite(stretched_layer, (0, y_offset))

    # Create a hard-edged shadow by duplicating the complete text layer's
    # alpha shape, recolouring it, and offsetting it. No blur is applied.
    if shadow_enabled and (shadow_x != 0 or shadow_y != 0):
        shadow_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        shadow_colour_layer = Image.new(
            "RGBA",
            (WIDTH, HEIGHT),
            hex_to_rgb(shadow_color) + (0,)
        )
        shadow_colour_layer.putalpha(text_layer.getchannel("A"))
        shadow_layer.paste(shadow_colour_layer, (shadow_x, shadow_y))
        image = Image.alpha_composite(image, shadow_layer)

    # The original text and its stroke sit above the shadow.
    image = Image.alpha_composite(image, text_layer)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer

# ---- routes ----
@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        text = request.form.get("text", "")
        font_key = request.form.get("font", DEFAULT_FONT)

        text_color = request.form.get("text_color", "#000000")
        bg_color = request.form.get("bg_color", "#f5f0e6")

        try:
            text_size_percent = int(request.form.get("text_size", 100)) / 100
        except Exception:
            text_size_percent = 0.12

        try:
            line_spacing_percent = int(request.form.get("line_spacing", 40))
            line_spacing_percent = max(-20, min(100, line_spacing_percent))
        except Exception:
            line_spacing_percent = 40

        try:
            vertical_stretch_percent = int(request.form.get("vertical_stretch", 100))
            vertical_stretch_percent = max(10, min(300, vertical_stretch_percent))
        except Exception:
            vertical_stretch_percent = 100

        try:
            text_alpha = int(int(request.form.get("text_alpha", 100)) * 255 / 100)
        except Exception:
            text_alpha = 255

        try:
            bg_alpha = int(int(request.form.get("bg_alpha", 100)) * 255 / 100)
        except Exception:
            bg_alpha = 255

        stroke_enabled = request.form.get("stroke_enabled") == "on"
        stroke_color = request.form.get("stroke_color", "#000000")
        try:
            stroke_width = max(0, min(100, int(request.form.get("stroke_width", 8))))
        except Exception:
            stroke_width = 8

        shadow_enabled = request.form.get("shadow_enabled") == "on"
        shadow_color = request.form.get("shadow_color", "#000000")
        try:
            shadow_x = max(-300, min(300, int(request.form.get("shadow_x", 20))))
        except Exception:
            shadow_x = 20
        try:
            shadow_y = max(-300, min(300, int(request.form.get("shadow_y", 20))))
        except Exception:
            shadow_y = 20

        return send_file(
            generate_image(
                text=text,
                font_key=font_key,
                text_color=text_color,
                bg_color=bg_color,
                text_size_percent=text_size_percent,
                text_alpha=text_alpha,
                bg_alpha=bg_alpha,
                line_spacing_percent=line_spacing_percent,
                vertical_stretch_percent=vertical_stretch_percent,
                stroke_enabled=stroke_enabled,
                stroke_color=stroke_color,
                stroke_width=stroke_width,
                shadow_enabled=shadow_enabled,
                shadow_color=shadow_color,
                shadow_x=shadow_x,
                shadow_y=shadow_y
            ),
            mimetype="image/png"
        )

    return render_template("index.html")

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)

