from datetime import date, timedelta
import unicodedata


def normalize(value):
    value = unicodedata.normalize('NFD', str(value or '').casefold())
    return ''.join(char for char in value if unicodedata.category(char) != 'Mn').strip()


def quantity_limit(unit):
    unit = normalize(unit)
    if unit in ('pieza', 'piezas', 'pza', 'pzas', 'paquete', 'paquetes', 'unidad', 'unidades'):
        return 1000
    return 500


def expiry_limit_days(category):
    category = normalize(category)
    if any(word in category for word in ('verdura', 'fruta', 'hortaliza', 'fresco')):
        return 30
    if any(word in category for word in ('lacteo', 'carne', 'pescado', 'refrigerado')):
        return 14
    if any(word in category for word in ('enlatado', 'conserva', 'seco', 'grano', 'abarrote', 'cereal', 'legumbre')):
        return 730
    return 365


def validate_food_dates_and_quantity(quantity, category, unit, expiration, reference_date=None):
    reference_date = reference_date or date.today()
    max_quantity = quantity_limit(unit)
    max_days = expiry_limit_days(category)
    if quantity < 1 or quantity > max_quantity:
        raise ValueError(f'La cantidad debe ser un entero entre 1 y {max_quantity} {unit or "unidades"} por registro.')
    if expiration < reference_date:
        raise ValueError('La fecha de caducidad no puede estar vencida.')
    if expiration > reference_date + timedelta(days=max_days):
        raise ValueError(f'La caducidad para la categoría {category} no puede superar {max_days} días desde la recepción. Verifica la fecha de la etiqueta.')
