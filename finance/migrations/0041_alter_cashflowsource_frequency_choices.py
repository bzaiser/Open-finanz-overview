# Generated manually to match existing migrations (makemigrations runs on target system).

from django.db import migrations, models


FREQUENCY_CHOICES = [
    ('monthly', 'Monthly'),
    ('quarterly', 'Quarterly'),
    ('semi_annual', 'Semi-annual'),
    ('yearly', 'Yearly'),
]


class Migration(migrations.Migration):

    dependencies = [
        ('finance', '0040_pension_death_benefit_alter_pension_current_value'),
    ]

    operations = [
        migrations.AlterField(
            model_name='cashflowsource',
            name='frequency',
            field=models.CharField(choices=FREQUENCY_CHOICES, default='monthly', max_length=20, verbose_name='Frequency'),
        ),
        migrations.AlterField(
            model_name='pendingtransaction',
            name='frequency',
            field=models.CharField(choices=FREQUENCY_CHOICES, default='monthly', max_length=20, verbose_name='Frequency'),
        ),
        migrations.AlterField(
            model_name='insurancepolicy',
            name='payment_frequency',
            field=models.CharField(choices=FREQUENCY_CHOICES, default='monthly', max_length=20, verbose_name='Zahlweise'),
        ),
    ]
