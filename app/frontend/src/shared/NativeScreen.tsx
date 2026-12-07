import { memo, useEffect, useState } from 'react';
import type { ScreenAsset } from 'workspace:screens';
import { errorMessage } from './http';

/** Only checked-in HTML bodies from the build manifest may enter this adapter. */
export const NativeScreen = memo(function NativeScreen({ screen }: { screen: ScreenAsset }) {
  const [error, setError] = useState('');
  useEffect(() => {
    if (screen.script) import(screen.script).catch((e) => setError(errorMessage(e)));
  }, [screen]);
  // Each controller owns the subtree and its document-level listeners for this page.
  return (
    <>
      {error && (
        <p className="workspace-error" role="alert">
          Unable to open this section. {error}
        </p>
      )}
      <div className="feature-content" dangerouslySetInnerHTML={{ __html: screen.markup }} />
    </>
  );
});
