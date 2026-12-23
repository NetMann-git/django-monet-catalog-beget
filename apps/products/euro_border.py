"""Remove the artificial circular frame without retaining pixels outside it."""
from PIL import Image, ImageDraw, ImageStat


def disk(radius):
    mask = Image.new('L', (768, 768))
    ImageDraw.Draw(mask).ellipse((384-radius, 384-radius, 383+radius, 383+radius), fill=255)
    return mask


def neutralize(rgb):
    if rgb.size != (768, 768) or rgb.mode != 'RGB':
        raise ValueError('Ожидается RGB 768×768')
    band = disk(370)
    ImageDraw.Draw(band).ellipse((30, 30, 737, 737), fill=0)
    color = tuple(ImageStat.Stat(rgb, band).median)
    result = Image.new('RGB', rgb.size, color)
    result.paste(rgb, mask=disk(375))
    return result


def border_warning(rgb):
    band = disk(370)
    ImageDraw.Draw(band).ellipse((30, 30, 737, 737), fill=0)
    if max(ImageStat.Stat(rgb, band).stddev) > 18:
        return 'Неоднородная граница. Проверьте, целиком ли виден обод и нет ли лишнего фона.'
    return 'Проверьте резкость и целостность обода перед одобрением.'
