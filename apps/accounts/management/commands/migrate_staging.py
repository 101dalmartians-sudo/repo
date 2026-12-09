import os

from django.conf import settings
from django.core.management import BaseCommand, call_command
from django.core.management.base import CommandError


class Command(BaseCommand):
    help = 'Apply migrations only to the independently identified staging database.'

    def handle(self, *args, **options):
        if os.environ.get('APP_ENVIRONMENT') != 'staging' or not os.environ.get('DATABASE_URL'):
            raise CommandError('Staging migration requires a staging environment and database URL.')

        database = settings.DATABASES['default']
        expected = {
            'HOST': os.environ.get('STAGING_DB_EXPECTED_HOST'),
            'PORT': os.environ.get('STAGING_DB_EXPECTED_PORT'),
            'NAME': os.environ.get('STAGING_DB_EXPECTED_NAME'),
        }
        if database.get('ENGINE') != 'django.db.backends.postgresql' or any(
            not value or str(database.get(key, '')) != value
            for key, value in expected.items()
        ):
            raise CommandError('Database does not match the approved staging target.')

        allowed_options = {'sslmode', 'sslrootcert', 'sslcert', 'sslkey'}
        if set(database.get('OPTIONS', {})) - allowed_options:
            raise CommandError('Unsupported database connection options for staging migration.')

        call_command('migrate', database='default', interactive=False, verbosity=options['verbosity'])
