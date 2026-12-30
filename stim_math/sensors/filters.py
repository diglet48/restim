import numpy as np


# scipy implementation
# class HighPass:
#     def __init__(self, bandlimit, samplerate):
#         self.sos = scipy.signal.butter(1, bandlimit, 'highpass', fs=samplerate, output='sos')
#         self.zi = scipy.signal.sosfilt_zi(self.sos)
#         self.zi *= 0
#
#     def update(self, data):
#         out, self.zi = scipy.signal.sosfilt(self.sos, [data], zi=self.zi)
#         return out[0]

# numpy implementation, does not depend on scipy
# implements 1st order butterworth filter
class HighPass:
    def __init__(self, bandlimit, samplerate):
        K = np.tan(np.pi * bandlimit / samplerate)
        alpha = (1 - K) / (1 + K)
        self.b = np.array([(1 + alpha) / 2, -(1 + alpha) / 2])
        self.a = np.array([1, -alpha])

        self.zi = np.array([0])

    def update(self, data):
        out = self.b[0] * data + self.zi
        self.zi = self.b[1] * data - self.a[1] * out
        return out[0]


class VariableRateHighPass:
    """
    1st order high-pass for samples that arrive at irregular intervals.
    """
    def __init__(self, bandlimit):
        self.bandlimit = bandlimit
        self.last_input = None
        self.last_output = 0.0

    def update(self, data, dt):
        """
        :param data: new sample
        :param dt: seconds since the previous sample
        """
        if self.last_input is None:
            self.last_input = data
        alpha = np.exp(-2 * np.pi * self.bandlimit * max(dt, 0))
        self.last_output = alpha * (self.last_output + data - self.last_input)
        self.last_input = data
        return self.last_output
