import * as Sentry from "@sentry/nextjs";

import { clientOptions } from "@/lib/sentry-options";

Sentry.init(clientOptions());
