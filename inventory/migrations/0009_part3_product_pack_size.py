# Generated for Part 3: pack_size unit conversion on Product

from decimal import Decimal
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0008_part2_invoice_payment_and_manual_audit'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='pack_size',
            field=models.DecimalField(
                decimal_places=3,
                default=Decimal('1.000'),
                help_text='Stock units per 1 priced pack (e.g. 100 if stock is in ml and price is per 100ml bottle)',
                max_digits=10,
            ),
        ),
        migrations.AlterField(
            model_name='product',
            name='min_stock_alert',
            field=models.IntegerField(default=5, help_text='Reorder threshold trigger (in packs/bottles)'),
        ),
    ]
