# Generated for Part 2: invoice payment metadata, UPI session webhook fields & manual override audit log

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('inventory', '0007_part1_kyc_encryption_and_rate_limit'),
    ]

    operations = [
        migrations.AddField(
            model_name='invoice',
            name='payment_id',
            field=models.CharField(blank=True, db_index=True, default='', help_text='Gateway payment ID or manual reference', max_length=120),
        ),
        migrations.AddField(
            model_name='invoice',
            name='payment_timestamp',
            field=models.DateTimeField(blank=True, help_text='Exact time when payment was confirmed', null=True),
        ),
        migrations.AddField(
            model_name='upipaymentsession',
            name='failure_reason',
            field=models.CharField(blank=True, default='', max_length=255),
        ),
        migrations.AddField(
            model_name='upipaymentsession',
            name='invoice',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='upi_sessions', to='inventory.invoice'),
        ),
        migrations.AddField(
            model_name='upipaymentsession',
            name='payment_link_url',
            field=models.URLField(blank=True, default='', max_length=500),
        ),
        migrations.AddField(
            model_name='upipaymentsession',
            name='pending_cart_json',
            field=models.TextField(blank=True, default='', help_text='Cart snapshot so webhook can auto-create bill idempotently'),
        ),
        migrations.AddField(
            model_name='upipaymentsession',
            name='webhook_event_id',
            field=models.CharField(blank=True, default='', max_length=120),
        ),
        migrations.AlterField(
            model_name='upipaymentsession',
            name='gateway',
            field=models.CharField(default='RAZORPAY', max_length=20),
        ),
        migrations.AlterField(
            model_name='upipaymentsession',
            name='status',
            field=models.CharField(choices=[('PENDING', 'Waiting'), ('PAID', 'Paid'), ('FAILED', 'Failed'), ('EXPIRED', 'Expired')], default='PENDING', max_length=20),
        ),
        migrations.CreateModel(
            name='ManualPaymentAuditLog',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('client_invoice_id', models.CharField(blank=True, db_index=True, default='', max_length=100)),
                ('amount', models.DecimalField(decimal_places=2, max_digits=10)),
                ('reason', models.CharField(blank=True, default='', max_length=255)),
                ('ip_address', models.CharField(blank=True, default='', max_length=64)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('authorized_by', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
                ('invoice', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='manual_payment_audits', to='inventory.invoice')),
                ('store', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='manual_payment_audits', to='inventory.storeprofile')),
            ],
            options={
                'ordering': ['-created_at'],
            },
        ),
    ]
