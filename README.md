# AI Request Router

**AI-assisted request triage with human oversight and configurable approval policies.**

AIRR helps operations and support teams turn incoming requests into a clear review queue, classify them by category and priority, and track approval and delivery decisions.

## Product preview

- Review AI suggestions and approve or reject requests with a recorded reason.
- Configure model profiles and routing rules for different request types.
- Preview bounded automation policies before explicitly activating them.
- Follow request history, delivery records, and operational health in a web console.

[Watch the English browser demo](https://www.youtube.com/watch?v=nx6L5UTYPjk)

The demonstration uses synthetic data and internal delivery. External integrations require configuration and acceptance testing for each customer deployment.

## Engineering

Built with Python/FastAPI, PostgreSQL, React/TypeScript, and Docker. The design separates intake, classification, review policies, and delivery, with automated regression tests and versioned database migrations.

## About this repository

The code in this public repository is an earlier engineering sample, not the source of the current hosted product. Its original license and limitations remain applicable. The maintained product implementation is held separately; this README does not certify the historical sample for production use.

## Work with me

Available for workflow automation, backend integration, and customization of request-routing systems.

For project inquiries, contact [Belal on GitHub](https://github.com/Belal-A98).
