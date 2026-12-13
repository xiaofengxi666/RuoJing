"""Creator-side transport for the authenticated RuoJing media gateway."""

import base64
import io
import math

from PIL import Image, ImageOps

from ..operations import http_error_code


def reference_image(path, *, edit=False, size=None):
    with Image.open(path) as source:
        picture = ImageOps.exif_transpose(source).convert("RGB")
        if size:
            picture = ImageOps.pad(picture, size, color="black")
        elif edit:
            area = picture.width * picture.height
            scale = min(1, math.sqrt(3072**2 / area))
            scale = max(scale, math.sqrt(512**2 / area))
            if scale != 1:
                picture = picture.resize((max(1, math.ceil(picture.width * scale)),
                                          max(1, math.ceil(picture.height * scale))), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        picture.save(output, "JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(output.getvalue()).decode("ascii")


def receipt_config(config):
    # Renewing the creator's login must not change the identity of an accepted task.
    return {k: v for k, v in config.items() if k != "api_key"}


async def submit(client, config, kind, body, generation, error):
    operation = f"{kind}/generations"
    request = generation.begin(generation.mode, operation)
    response = await client.post(f"{config['base_url']}/{operation}", json=body,
                                 headers={"Authorization": f"Bearer {config['api_key']}"})
    if response.is_error:
        if response.status_code < 500 and response.status_code != 408:
            generation.rejected(request)
        raise error(f"华为云提交失败（HTTP {response.status_code}），请核对账号权限、模型参数与额度",
                    error_code=http_error_code(response.status_code))
    return request, response.json()
