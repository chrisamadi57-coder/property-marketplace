import * as Sentry from "@sentry/nextjs";

import { serverOptions } from "@/lib/sentry-options";

Sentry.init(serverOptions());
