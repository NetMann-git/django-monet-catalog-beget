# apps/products/models/__init__.py

from .badge import Badge
from .category import Category
from .product_model import Product                # новая Django-модель
from .product_attribute import ProductAttribute
from .product_gallery import ProductGalleryImage  # ← новая модель галереи
from .attribute_type import AttributeType  # ← типы характеристик
from .attribute_value import AttributeValue  # ← значение характеристик
from .brand import Brand  # ← Бренды
from .car_model import CarModel

from .equipment import EquipmentGroup, EquipmentOption
from .import_source import VehicleImportSource

from .coin import CoinCollectionPreset, CoinIssue, CoinIssueWish, CoinSpecimen, CoinSpecimenExchange, CoinSpecimenPhoto, CoinType
from .coin_hierarchy import Continent, Country, CurrencySystem, Denomination, Period

from .coin_helper import CoinHelper, HelperHold, HelperGoal, HelperReceipt, CoinPhotoGuide, CoinQuestion
from .euro_training import EuroTrainingPhoto
