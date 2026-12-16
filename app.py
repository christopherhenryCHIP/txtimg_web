import os
import io
import math
from flask import Flask, render_template, request, send_file
from PIL import Image, ImageDraw, ImageFont, ImageFilter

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


def bounded_int(value, default, minimum, maximum):
    try:
        return max(minimum, min(maximum, int(value)))
    except (TypeError, ValueError):
        return default


def apply_opacity(color, transparency_percent):
    """Convert a 0-100% transparency setting into an RGBA colour."""
    alpha = round(255 * (100 - transparency_percent) / 100)
    return hex_to_rgb(color) + (alpha,)


def generate_image(
    text,
    font_key,
    text_color="#000000",
    bg_color="#f5f0e6",
    text_size_percent=1.0,
    bg_alpha=255,
    line_spacing_percent=40,
    vertical_stretch_percent=100,
    text_transparency=0,
    stroke_enabled=False,
    stroke_color="#000000",
    stroke_width=8,
    stroke_transparency=0,
    shadow_enabled=False,
    shadow_color="#000000",
    shadow_angle=45,
    shadow_distance=28,
    shadow_transparency=0,
):
    font_path = FONTS.get(font_key, FONTS[DEFAULT_FONT])
    image = Image.new("RGBA", (WIDTH, HEIGHT), hex_to_rgb(bg_color) + (bg_alpha,))

    text = text.replace("\\r\\n", "\\n").replace("\\r", "\\n")
    lines = text.split("\\n")
    stroke_width = max(0, min(100, int(stroke_width))) if stroke_enabled else 0

    # Fit the longest line to approximately 96% of the canvas width.
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    low, high = 1, WIDTH * 2
    fitted_font_size = 1
    while low <= high:
        candidate_size = (low + high) // 2
        candidate_font = ImageFont.truetype(font_path, candidate_size, layout_engine=ImageFont.Layout.BASIC)
        longest_width = max(
            (probe.textbbox((0, 0), line or " ", font=candidate_font)[2]
             - probe.textbbox((0, 0), line or " ", font=candidate_font)[0])
            for line in lines
        )
        if longest_width + stroke_width * 2 <= WIDTH * 0.96:
            fitted_font_size = candidate_size
            low = candidate_size + 1
        else:
            high = candidate_size - 1

    font_size = max(1, int(fitted_font_size * text_size_percent))
    font = ImageFont.truetype(font_path, font_size, layout_engine=ImageFont.Layout.BASIC)
    line_spacing = int(font_size * line_spacing_percent / 100)

    # Render a clean text mask first. The stroke is generated separately using
    # a square maximum filter, producing sharp rather than rounded joins.
    mask = Image.new("L", (WIDTH, HEIGHT), 0)
    mask_draw = ImageDraw.Draw(mask)
    bbox = mask_draw.multiline_textbbox(
        (0, 0), text, font=font, spacing=line_spacing, align="center"
    )
    text_width = bbox[2] - bbox[0]
    text_height = bbox[3] - bbox[1]
    x = (WIDTH - text_width) / 2 - bbox[0]
    y = (HEIGHT - text_height) / 2 - bbox[1]
    mask_draw.multiline_text(
        (x, y), text, font=font, fill=255,
        spacing=line_spacing, align="center"
    )

    # Outside-only stroke: dilate the text mask, then subtract the original.
    if stroke_enabled and stroke_width > 0:
        filter_size = stroke_width * 2 + 1
        expanded_mask = mask.filter(ImageFilter.MaxFilter(filter_size))
        stroke_mask = Image.eval(
            ImageChops.subtract(expanded_mask, mask),
            lambda pixel: pixel
        )
        stroke_rgba = apply_opacity(stroke_color, stroke_transparency)
        stroke_layer = Image.new("RGBA", (WIDTH, HEIGHT), stroke_rgba[:3] + (255,))
        stroke_layer.putalpha(ImageChops.multiply(stroke_mask, Image.new("L", (WIDTH, HEIGHT), stroke_rgba[3])))
    else:
        stroke_layer = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))

    # Main text sits above the stroke.
    text_rgba = apply_opacity(text_color, text_transparency)
    text_layer = Image.new("RGBA", (WIDTH, HEIGHT), text_rgba[:3] + (255,))
    text_layer.putalpha(ImageChops.multiply(mask, Image.new("L", (WIDTH, HEIGHT), text_rgba[3])))

    # Stretch both text and stroke vertically, without changing horizontal size.
    if vertical_stretch_percent != 100:
        stretched_height = max(1, int(round(HEIGHT * vertical_stretch_percent / 100)))
        stroke_layer = stroke_layer.resize((WIDTH, stretched_height), Image.Resampling.LANCZOS)
        text_layer = text_layer.resize((WIDTH, stretched_height), Image.Resampling.LANCZOS)
        if stretched_height >= HEIGHT:
            top = (stretched_height - HEIGHT) // 2
            text_layer = text_layer.crop((0, top, WIDTH, top + HEIGHT))
            stroke_layer = stroke_layer.crop((0, top, WIDTH, top + HEIGHT))
        else:
            centred = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
            centred.alpha_composite(text_layer, (0, (HEIGHT - stretched_height) // 2))
            text_layer = centred
            centred_stroke = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
            centred_stroke.alpha_composite(stroke_layer, (0, (HEIGHT - stretched_height) // 2))
            stroke_layer = centred_stroke

    # Hard-edged shadow follows the text shape and uses angle + distance.
    if shadow_enabled and shadow_distance > 0:
        radians = math.radians(shadow_angle)
        offset_x = int(round(math.cos(radians) * shadow_distance))
        offset_y = int(round(math.sin(radians) * shadow_distance))

        # Include the stroke in the shadow silhouette when enabled.
        shadow_mask = mask
        if stroke_enabled and stroke_width > 0:
            shadow_mask = mask.filter(ImageFilter.MaxFilter(stroke_width * 2 + 1))
        if vertical_stretch_percent != 100:
            stretched_height = max(1, int(round(HEIGHT * vertical_stretch_percent / 100)))
            shadow_mask = shadow_mask.resize((WIDTH, stretched_height), Image.Resampling.LANCZOS)
            if stretched_height >= HEIGHT:
                top = (stretched_height - HEIGHT) // 2
                shadow_mask = shadow_mask.crop((0, top, WIDTH, top + HEIGHT))
            else:
                centred_mask = Image.new("L", (WIDTH, HEIGHT), 0)
                centred_mask.paste(shadow_mask, (0, (HEIGHT - stretched_height) // 2))
                shadow_mask = centred_mask

        shadow_colour = apply_opacity(shadow_color, shadow_transparency)
        shadow_layer = Image.new("RGBA", (WIDTH, HEIGHT), shadow_colour)
        shadow_layer.putalpha(
            ImageChops.multiply(shadow_mask, Image.new("L", (WIDTH, HEIGHT), shadow_colour[3]))
        )
        shifted_shadow = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
        shifted_shadow.alpha_composite(shadow_layer, (offset_x, offset_y))
        image = Image.alpha_composite(image, shifted_shadow)

    image = Image.alpha_composite(image, stroke_layer)
    image = Image.alpha_composite(image, text_layer)

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


# Import ImageChops separately to keep the image operations explicit.
from PIL import ImageChops


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        text = request.form.get("text", "")
        font_key = request.form.get("font", DEFAULT_FONT)
        text_color = request.form.get("text_color", "#000000")
        bg_color = request.form.get("bg_color", "#f5f0e6")

        text_size_percent = bounded_int(request.form.get("text_size", 100), 100, 1, 100) / 100
        line_spacing_percent = bounded_int(request.form.get("line_spacing", 40), 40, -20, 100)
        vertical_stretch_percent = bounded_int(request.form.get("vertical_stretch", 100), 100, 10, 300)

        bg_alpha = round(255 * bounded_int(request.form.get("bg_alpha", 100), 100, 0, 100) / 100)

        text_transparency_enabled = request.form.get("text_transparency_enabled") == "on"
        text_transparency = bounded_int(request.form.get("text_transparency", 0), 0, 0, 100) if text_transparency_enabled else 0

        stroke_enabled = request.form.get("stroke_enabled") == "on"
        stroke_color = request.form.get("stroke_color", "#000000")
        stroke_width = bounded_int(request.form.get("stroke_width", 8), 8, 0, 100)
        stroke_transparency_enabled = request.form.get("stroke_transparency_enabled") == "on"
        stroke_transparency = bounded_int(request.form.get("stroke_transparency", 0), 0, 0, 100) if stroke_transparency_enabled else 0

        shadow_enabled = request.form.get("shadow_enabled") == "on"
        shadow_color = request.form.get("shadow_color", "#000000")
        shadow_angle = bounded_int(request.form.get("shadow_angle", 45), 45, 0, 359)
        shadow_distance = bounded_int(request.form.get("shadow_distance", 28), 28, 0, 500)
        shadow_transparency_enabled = request.form.get("shadow_transparency_enabled") == "on"
        shadow_transparency = bounded_int(request.form.get("shadow_transparency", 0), 0, 0, 100) if shadow_transparency_enabled else 0

        return send_file(
            generate_image(
                text=text,
                font_key=font_key,
                text_color=text_color,
                bg_color=bg_color,
                text_size_percent=text_size_percent,
                bg_alpha=bg_alpha,
                line_spacing_percent=line_spacing_percent,
                vertical_stretch_percent=vertical_stretch_percent,
                text_transparency=text_transparency,
                stroke_enabled=stroke_enabled,
                stroke_color=stroke_color,
                stroke_width=stroke_width,
                stroke_transparency=stroke_transparency,
                shadow_enabled=shadow_enabled,
                shadow_color=shadow_color,
                shadow_angle=shadow_angle,
                shadow_distance=shadow_distance,
                shadow_transparency=shadow_transparency,
            ),
            mimetype="image/png",
        )

    return render_template("index.html")


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
