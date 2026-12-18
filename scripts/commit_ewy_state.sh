#!/usr/bin/env bash
# Exit 1 for retryable sync failures; exit 2 if the checkout is unsafe to reuse.
set -u
branch=${GITHUB_REF_NAME:?missing branch name}
retry_delay=${EWY_PUSH_RETRY_DELAY:-10}

if [[ -d "$(git rev-parse --git-path rebase-merge)" ||
      -d "$(git rev-parse --git-path rebase-apply)" ]]; then
  echo "::error::EWY checkout has an unfinished rebase" >&2
  exit 2
fi

git config user.name "lab-oasis-bot" && \
git config user.email "lab-oasis-bot@users.noreply.github.com" && \
git add -- data/ewy_cross.json data/ewy_daymarket.json data/snapshot.json data/snapshot.md || exit 2

if ! git diff --cached --quiet; then
  git commit -q -m "EWY cross state $(TZ=Asia/Seoul date +'%Y-%m-%d %H:%M')" || exit 2
fi

# Even when this check writes nothing, retry any commits left from a prior push.
for attempt in 1 2 3; do
  if git fetch -q origin "refs/heads/$branch"; then
    if git rebase -q FETCH_HEAD; then
      if [[ "$(git rev-parse FETCH_HEAD)" == "$(git rev-parse HEAD)" ]]; then
        exit 0
      fi
      git push -q origin "HEAD:refs/heads/$branch" && exit 0
    else
      # Do not leave conflict markers behind or overwrite another writer's data.
      git rebase --abort || exit 2
      echo "::error::EWY state conflicts with the upstream branch; local commit preserved" >&2
      exit 2
    fi
  fi
  if [[ "$attempt" -lt 3 ]]; then sleep "$retry_delay"; fi
done

echo "::error::EWY state could not be pushed after three attempts" >&2
exit 1
