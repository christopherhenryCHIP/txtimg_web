import os
import io
import base64
from flask import Flask, render_template, request
from PIL import Image, ImageDraw, ImageFont, ImageOps

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # 20 MB upload limit

WIDTH = 1320
HEIGHT = 2868

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FONT_DIR = os.path.join(BASE_DIR, "fonts")
FONTS = {
    "arial": os.path.join(FONT_DIR, "arial bold.ttf"),
    "times": os.path.join(FONT_DIR, "times new roman.ttf"),
}
DEFAULT_FONT = "arial"


def hex_to_rgb(value, fallback="#000000"):
    try:
        value = (value or fallback).strip().lstrip("#")
        if len(value) != 6:
            raise ValueError
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))
    except (AttributeError, ValueError):
        value = fallback.lstrip("#")
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def clamp_int(value, default, minimum, maximum):
    try:
        return max(minimum, min(maximum, int(value)))
    except (TypeError, ValueError):
        return default


def load_uploaded_background(file_storage, encoded_image=None):
    try:
        if file_storage and file_storage.filename:
            image = Image.open(file_storage.stream)
        elif encoded_image:
            raw = base64.b64decode(encoded_image)
            image = Image.open(io.BytesIO(raw))
        else:
            return None
        return ImageOps.exif_transpose(image).convert("RGBA")
    except Exception:
        return None


def fit_text_font(draw, lines, font_path, canvas_width, margin_percent):
    """Find one font size that makes the widest line fit within the usable width."""
    usable_width = max(1, int(canvas_width * (1 - margin_percent / 100)))
    if not lines:
        return ImageFont.truetype(font_path, 1)

    low, high = 1, max(2, canvas_width * 2)
    best = 1
    while low <= high:
        middle = (low + high) // 2
        font = ImageFont.truetype(font_path, middle)
        widest = max((draw.textbbox((0, 0), line, font=font)[2] -
                      draw.textbbox((0, 0), line, font=font)[0]
                      for line in lines), default=0)
        if widest <= usable_width:
            best = middle
            low = middle + 1
        else:
            high = middle - 1
    return ImageFont.truetype(font_path, best)


def generate_image(
    text,
    font_key="arial",
    text_color="#000000",
    bg_color="#f5f0e6",
    text_scale=100,
    line_spacing=0,
    vertical_stretch=100,
    text_alpha=255,
    bg_alpha=255,
    uploaded_background=None,
    background_mode="fill",
):
    font_path = FONTS.get(font_key, FONTS[DEFAULT_FONT])
    if not os.path.isfile(font_path):
        raise FileNotFoundError(f"Font file not found: {font_path}")

    if uploaded_background is not None:
        if background_mode == "original":
            canvas_width, canvas_height = uploaded_background.size
            background = uploaded_background.copy()
        else:
            canvas_width, canvas_height = WIDTH, HEIGHT
            background = ImageOps.fit(
                uploaded_background,
                (canvas_width, canvas_height),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
    else:
        canvas_width, canvas_height = WIDTH, HEIGHT
        background = Image.new(
            "RGBA",
            (canvas_width, canvas_height),
            hex_to_rgb(bg_color) + (bg_alpha,),
        )

    background = background.convert("RGBA")

    normalized_text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized_text.split("\n")
    if not normalized_text.strip():
        lines = []

    text_layer = Image.new("RGBA", (canvas_width, canvas_height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(text_layer)

    if lines:
        # Fit the longest line to the image width, then apply the overall scale.
        margin_percent = 4
        font = fit_text_font(draw, lines, font_path, canvas_width, margin_percent)
        scaled_size = max(1, int(font.size * text_scale / 100))
        font = ImageFont.truetype(font_path, scaled_size)

        # Recheck after scaling so the text never clips the canvas.
        widest = max((draw.textbbox((0, 0), line, font=font)[2] -
                      draw.textbbox((0, 0), line, font=font)[0]
                      for line in lines), default=0)
        max_width = int(canvas_width * 0.96)
        if widest > max_width and widest:
            font = ImageFont.truetype(font_path, max(1, int(scaled_size * max_width / widest)))

        line_gap = int(font.size * line_spacing / 100)
        boxes = [draw.textbbox((0, 0), line if line else " ", font=font) for line in lines]
        line_heights = [max(1, box[3] - box[1]) for box in boxes]
        total_height = sum(line_heights) + line_gap * max(0, len(lines) - 1)

        # Render the un-stretched text block to its own tight layer.
        widest_line = max(
            (draw.textbbox((0, 0), line, font=font)[2] -
             draw.textbbox((0, 0), line, font=font)[0] for line in lines),
            default=1,
        )
        block = Image.new("RGBA", (max(1, widest_line + 4), max(1, total_height + 4)), (0, 0, 0, 0))
        block_draw = ImageDraw.Draw(block)
        y_cursor = 2
        for line, box, line_height in zip(lines, boxes, line_heights):
            line_width = box[2] - box[0]
            x_pos = (block.width - line_width) / 2 - box[0]
            block_draw.text(
                (x_pos, y_cursor - box[1]),
                line,
                font=font,
                fill=hex_to_rgb(text_color) + (text_alpha,),
            )
            y_cursor += line_height + line_gap

        # Stretch only vertically. Horizontal pixel dimensions are preserved.
        stretch_height = max(1, int(block.height * vertical_stretch / 100))
        if stretch_height != block.height:
            block = block.resize((block.width, stretch_height), Image.Resampling.BICUBIC)

        paste_x = (canvas_width - block.width) // 2
        paste_y = (canvas_height - block.height) // 2
        text_layer.alpha_composite(block, (paste_x, paste_y))

    result = Image.alpha_composite(background, text_layer)
    output = io.BytesIO()
    result.save(output, format="PNG")
    output.seek(0)
    return output


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        text = request.form.get("text", "")
        font_key = request.form.get("font", DEFAULT_FONT)
        text_color = request.form.get("text_color", "#000000")
        bg_color = request.form.get("bg_color", "#f5f0e6")
        text_scale = clamp_int(request.form.get("text_scale"), 100, 10, 200)
        line_spacing = clamp_int(request.form.get("line_spacing"), 0, -20, 100)
        vertical_stretch = clamp_int(request.form.get("vertical_stretch"), 100, 10, 300)
        text_alpha_percent = clamp_int(request.form.get("text_alpha"), 100, 0, 100)
        bg_alpha_percent = clamp_int(request.form.get("bg_alpha"), 100, 0, 100)
        text_alpha = round(text_alpha_percent * 255 / 100)
        bg_alpha = round(bg_alpha_percent * 255 / 100)

        background_file = request.files.get("background_image")
        previous_background_data = request.form.get("background_data", "")
        uploaded_background = load_uploaded_background(background_file, previous_background_data)

        if background_file and background_file.filename:
            background_file.stream.seek(0)
            retained_background_data = base64.b64encode(background_file.read()).decode("ascii")
        else:
            retained_background_data = previous_background_data
        background_mode = request.form.get("background_mode", "fill")
        if background_mode not in ("fill", "original"):
            background_mode = "fill"

        try:
            output = generate_image(
                text=text,
                font_key=font_key,
                text_color=text_color,
                bg_color=bg_color,
                text_scale=text_scale,
                line_spacing=line_spacing,
                vertical_stretch=vertical_stretch,
                text_alpha=text_alpha,
                bg_alpha=bg_alpha,
                uploaded_background=uploaded_background,
                background_mode=background_mode,
            )
            image_data = base64.b64encode(output.getvalue()).decode("ascii")
            settings = {
                "text": text,
                "font": font_key,
                "text_color": text_color,
                "bg_color": bg_color,
                "text_scale": text_scale,
                "line_spacing": line_spacing,
                "vertical_stretch": vertical_stretch,
                "text_alpha": text_alpha_percent,
                "bg_alpha": bg_alpha_percent,
                "background_mode": background_mode,
                "has_background_image": uploaded_background is not None,
                "background_data": retained_background_data,
            }
            return render_template("index.html", image_data=image_data, settings=settings)
        except Exception as error:
            return render_template("index.html", error=str(error)), 400

    return render_template("index.html", settings={
        "text": "",
        "font": DEFAULT_FONT,
        "text_color": "#000000",
        "bg_color": "#f5f0e6",
        "text_scale": 100,
        "line_spacing": 0,
        "vertical_stretch": 100,
        "text_alpha": 100,
        "bg_alpha": 100,
        "background_mode": "fill",
        "has_background_image": False,
    })


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
