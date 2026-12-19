# Generated for Part 1: encrypted PAN, last-4-only Aadhaar, KYC audit & rate limiting

from django.db import migrations, models
import django.db.models.deletion


def migrate_existing_kyc_data(apps, schema_editor):
    """Safely convert any old plaintext PAN/Aadhaar into encrypted/masked/last4 before removing old columns."""
    from inventory.services.kyc import encrypt_pan, hash_pan, mask_pan

    StoreProfile = apps.get_model('inventory', 'StoreProfile')
    for store in StoreProfile.objects.all():
        old_pan = (getattr(store, 'pan_number', None) or '').strip().upper()
        old_aadhaar = ''.join(filter(str.isdigit, str(getattr(store, 'aadhaar_number', None) or '')))

        if old_pan:
            store.pan_encrypted = encrypt_pan(old_pan)
            store.pan_masked = mask_pan(old_pan)
            store.pan_hash = hash_pan(old_pan)
        if len(old_aadhaar) >= 4:
            store.aadhaar_last4 = old_aadhaar[-4:]
        if store.kyc_status == 'REJECTED':
            store.kyc_status = 'FAILED'
        store.save()


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0006_storeprofile_paytm_and_upipaymentsession_gateway'),
    ]

    operations = [
        migrations.AddField(
            model_name='storeprofile',
            name='aadhaar_last4',
            field=models.CharField(blank=True, default='', help_text='Only last 4 digits of Aadhaar are stored', max_length=4),
        ),
        migrations.AddField(
            model_name='storeprofile',
            name='kyc_consent_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='storeprofile',
            name='kyc_consent_given',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='storeprofile',
            name='kyc_failure_reason',
            field=models.CharField(blank=True, default='', max_length=255),
        ),
        migrations.AddField(
            model_name='storeprofile',
            name='kyc_provider',
            field=models.CharField(blank=True, default='sandbox', max_length=40),
        ),
        migrations.AddField(
            model_name='storeprofile',
            name='kyc_reference_id',
            field=models.CharField(blank=True, default='', help_text='Provider reference ID for KYC audit', max_length=120),
        ),
        migrations.AddField(
            model_name='storeprofile',
            name='kyc_verified_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='storeprofile',
            name='owner_full_name',
            field=models.CharField(blank=True, default='', help_text='Owner legal name used for PAN matching', max_length=150),
        ),
        migrations.AddField(
            model_name='storeprofile',
            name='pan_encrypted',
            field=models.TextField(blank=True, default='', help_text='Fernet-encrypted PAN stored safely at rest'),
        ),
        migrations.AddField(
            model_name='storeprofile',
            name='pan_hash',
            field=models.CharField(blank=True, db_index=True, default='', help_text='HMAC-SHA256 hash for duplicate PAN lookup', max_length=64),
        ),
        migrations.AddField(
            model_name='storeprofile',
            name='pan_masked',
            field=models.CharField(blank=True, default='', help_text='Masked PAN (e.g. ABCDE****F)', max_length=10),
        ),
        migrations.AlterField(
            model_name='storeprofile',
            name='kyc_status',
            field=models.CharField(choices=[('PENDING', 'Pending'), ('VERIFIED', 'Verified'), ('FAILED', 'Failed')], default='PENDING', max_length=20),
        ),
        migrations.RunPython(migrate_existing_kyc_data, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name='storeprofile',
            name='aadhaar_number',
        ),
        migrations.RemoveField(
            model_name='storeprofile',
            name='pan_number',
        ),
        migrations.CreateModel(
            name='KycVerificationAttempt',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ip_address', models.CharField(blank=True, db_index=True, default='', max_length=64)),
                ('attempt_type', models.CharField(choices=[('PAN_CHECK', 'PAN Check'), ('AADHAAR_OTP_SEND', 'Aadhaar OTP Send'), ('AADHAAR_OTP_VERIFY', 'Aadhaar OTP Verify'), ('DIGILOCKER', 'DigiLocker Verify'), ('REGISTER_KYC', 'Registration KYC')], default='REGISTER_KYC', max_length=30)),
                ('status', models.CharField(choices=[('SUCCESS', 'Success'), ('FAILED', 'Failed'), ('RATE_LIMITED', 'Rate Limited')], default='SUCCESS', max_length=20)),
                ('pan_masked', models.CharField(blank=True, default='', max_length=10)),
                ('aadhaar_last4', models.CharField(blank=True, default='', max_length=4)),
                ('provider', models.CharField(blank=True, default='sandbox', max_length=40)),
                ('reference_id', models.CharField(blank=True, default='', max_length=120)),
                ('failure_reason', models.CharField(blank=True, default='', max_length=255)),
                ('created_at', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('store', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='kyc_attempts', to='inventory.storeprofile')),
            ],
            options={
                'ordering': ['-created_at'],
            },
        ),
    ]
